# Make an IAMF (Eclipsa Audio) copy of a sound track: layout tables, source rules, sound coding, FFmpeg command and the checks (D-309).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: src/engine/remux_helper.py asks `plan_for_movie` which track could become an IAMF copy and what that costs the
# sound (the `iamfPlan` the app shows), and `run_iamf_job` there calls `build_command`, `measure_loudness` and
# `verify_file` from here. Everything above `measure_loudness` is pure: probe dictionaries in, text and lists out, so the
# tests need no media files for the rules. The functions that start FFmpeg take the tool paths as an argument and never
# search for them. IAMF is the open format the Alliance for Open Media publishes: https://aomediacodec.github.io/iamf/
"""What this module knows, measured on FFmpeg 9.1 on 10 December 2026 and not assumed:

- FFmpeg's IAMF writer exits successfully even when the sound streams are given in the wrong order. IAMF wants every
  speaker PAIR first (front, side, back, top front, top back) and then the single channels (centre, then LFE). The table
  `LAYOUTS` fixes that order, `build_command` always writes in it, and `verify_file` decodes every stream again and
  compares it with the matching source channels, so a wrong order cannot pass as a success.
- Lossless sound goes in as 16-bit FLAC or 24-bit uncompressed PCM. 24-bit FLAC is not used because the reference IAMF
  decoder crashes on it. Lossy sound goes in as Opus.
- AAC cannot be written: FFmpeg 9.1's IAMF writer stops with "Not yet implemented in FFmpeg, patches welcome" for
  AAC (both the built-in encoder and Apple's), in MP4 and in a raw .iamf file. `aac_works` tries it for real, so a later
  FFmpeg that can do it is picked up with no code change; until then asking for AAC gives a plain refusal.
- Lengths are kept exactly for PCM, FLAC and Opus. Label text with commas, colons or bars would break FFmpeg's option
  syntax, so `safe_label` removes them.
Nothing here has been played on a real IAMF device.
"""
# json reads FFprobe's answer.
import json
# math checks for infinite and not-a-number loudness values.
import math
# os checks that a reference decoder file exists and may be run.
import os
# re parses FFmpeg's text output.
import re
# shutil checks free disk space before the big decoded sound file is written.
import shutil
# subprocess starts FFmpeg and FFprobe without a shell (https://docs.python.org/3/library/subprocess.html).
import subprocess
# tempfile makes the short-named working folder the reference decoder runs in.
import tempfile
# Path finds the decoder bundled in the app.
from pathlib import Path

import dts_variant

# Raised when the IAMF sound added INSIDE a movie cannot be made or fails its check. The movie itself is fine, so the caller
# makes the normal MP4 without the IAMF sound and says so, instead of throwing the whole job away (b85 fix, issue found on
# the real run of 13 December 2026).
class IamfSoundFailed(RuntimeError):
    pass


# The file name ending of the finished file, before the extension: <name>_IAMF.mp4 (plan, step 1a).
OUTPUT_SUFFIX = '_IAMF'
# The extension of the finished file.
OUTPUT_EXTENSION = '.mp4'
# Output containers that cannot hold an IAMF stream group: FFmpeg copies the sound into them and silently loses the
# groups (measured for MKV and MOV, issue #336; WebM is the same family as MKV).
OUTPUTS_THAT_LOSE_IAMF = ('.mkv', '.mov', '.webm')
# The environment variable that names a reference decoder (libiamf's iamfdec, built without AAC) for developer tests.
REFERENCE_ENVIRONMENT = 'MEEDYA_IAMFDEC'
# The file name of the bundled reference decoder, in Contents/MacOS.
DECODER_NAME = 'iamfdec'
# The decoder's own number for each speaker system (its `-s` option), measured by decoding real files (D-312):
# 5.1 = B (1), 5.1.2 = C (2), 5.1.4 = D (3), 7.1 = I (8), 7.1.4 = J (9), 7.1.2 = extension 712 (10), 3.1.2 = extension 312 (11).
DECODER_LAYOUT_IDS = {'5.1': 1, '5.1.2': 2, '5.1.4': 3, '7.1': 8, '7.1.4': 9, '7.1.2': 10, '3.1.2': 11}
# An ambisonic scene is rendered to plain stereo (system A, 0) for its check: only length and "not silent" are compared.
DECODER_SCENE_LAYOUT_ID = 0
# The order of the channels in the decoder's WAV, by IAMF channel name, measured per layout with a different tone on every
# channel (D-312). Note the 7.1 family: side pair before the back pair, unlike IAMF's own storage order.
DECODER_CHANNEL_ORDER = {
    '5.1': ['FL', 'FR', 'FC', 'LFE', 'SL', 'SR'],
    '5.1.2': ['FL', 'FR', 'FC', 'LFE', 'SL', 'SR', 'TFL', 'TFR'],
    '5.1.4': ['FL', 'FR', 'FC', 'LFE', 'SL', 'SR', 'TFL', 'TFR', 'TBL', 'TBR'],
    '7.1': ['FL', 'FR', 'FC', 'LFE', 'SL', 'SR', 'BL', 'BR'],
    '7.1.2': ['FL', 'FR', 'FC', 'LFE', 'SL', 'SR', 'BL', 'BR', 'TFL', 'TFR'],
    '7.1.4': ['FL', 'FR', 'FC', 'LFE', 'SL', 'SR', 'BL', 'BR', 'TFL', 'TFR', 'TBL', 'TBR'],
    '3.1.2': ['FL', 'FR', 'FC', 'LFE', 'TFL', 'TFR'],
}
# The decoder's output file name inside its working folder (short, because it cuts longer output paths at 128 bytes).
CHECK_WAV_NAME = 'c.wav'
# Sample rates a lossless IAMF track may have (anything else is refused rather than resampled).
LOSSLESS_RATES = (44100, 48000, 96000)
# Whether AAC sound may be offered. It is not (D-312): FFmpeg 9.1's writer refuses AAC in IAMF, and even if a later one
# accepts it, the bundled reference decoder has no AAC decoder, so a file could not be checked. `aac_works` and the AAC
# branch of `choose_coding` stay, so switching this to True later is the whole change.
AAC_OFFERED = False
# Opus works at 48 kHz, so a lossy track is resampled to it.
OPUS_RATE = 48000
# Opus quality setting, 1 to 5 (D-385): kbit/s per channel for each level, true variable bit rate. The numbers are the
# midpoints of FDK AAC's documented VBR range per channel (26, 36, 52, 68, 104), so the default level 3 gives the same
# bit rate per channel as the default AAC level 3. A speaker pair is two channels, a single channel is one.
OPUS_KBPS_PER_CHANNEL = {'1': 26, '2': 36, '3': 52, '4': 68, '5': 104}
# The environment variable the app sets from Settings, Audio, "Opus quality (IAMF sound)".
OPUS_LEVEL_ENVIRONMENT = 'MEEDYA_OPUS_LEVEL'
# The chosen Opus level as text '1' to '5'; anything else reads as the default 3. Input: an environment dict (default: the
# real one). No side effects.
def opus_level(environment=None):
    value = (os.environ if environment is None else environment).get(OPUS_LEVEL_ENVIRONMENT, '3')
    return value if value in OPUS_KBPS_PER_CHANNEL else '3'


# The Opus bit rates in kbit/s for a level: (one speaker pair, one single channel). No side effects.
def opus_rates(level=None):
    per_channel = OPUS_KBPS_PER_CHANNEL[level if level in OPUS_KBPS_PER_CHANNEL else opus_level()]
    return per_channel * 2, per_channel


# Highest ambisonic order stage 1 writes (third order is 16 channels; the Simple profile allows 16 at most).
MAX_AMBISONIC_ORDER = 3

# Every speaker layout stage 1 writes. Key: the IAMF layout name, which is also FFmpeg's name for it. Value:
#   pairs    the speaker pairs in the order IAMF stores them (each pair becomes one two-channel sound stream);
#   singles  the single channels that follow, in order (each becomes one one-channel sound stream);
#   system   the name FFmpeg uses for this layout in a mix presentation (`sound_system=`).
# The order of the whole layout is therefore the pairs, flattened, then the singles. FFmpeg describes the layer it wrote in
# exactly this order (for 7.1.4: FL+FR+SL+SR+BL+BR+TFL+TFR+TBL+TBR+FC+LFE), which `verify_file` compares.
LAYOUTS = {
    '5.1': {'pairs': [('FL', 'FR'), ('SL', 'SR')], 'singles': ['FC', 'LFE'], 'ffmpeg': '5.1(side)',
            'system': '5.1(side)'},
    '7.1': {'pairs': [('FL', 'FR'), ('SL', 'SR'), ('BL', 'BR')], 'singles': ['FC', 'LFE'], 'ffmpeg': '7.1',
            'system': '7.1'},
    '3.1.2': {'pairs': [('FL', 'FR'), ('TFL', 'TFR')], 'singles': ['FC', 'LFE'], 'ffmpeg': '3.1.2', 'system': '3.1.2'},
    '5.1.2': {'pairs': [('FL', 'FR'), ('SL', 'SR'), ('TFL', 'TFR')], 'singles': ['FC', 'LFE'], 'ffmpeg': '5.1.2',
              'system': '5.1.2'},
    '5.1.4': {'pairs': [('FL', 'FR'), ('SL', 'SR'), ('TFL', 'TFR'), ('TBL', 'TBR')], 'singles': ['FC', 'LFE'],
              'ffmpeg': '5.1.4', 'system': '5.1.4'},
    '7.1.2': {'pairs': [('FL', 'FR'), ('SL', 'SR'), ('BL', 'BR'), ('TFL', 'TFR')], 'singles': ['FC', 'LFE'],
              'ffmpeg': '7.1.2', 'system': '7.1.2'},
    '7.1.4': {'pairs': [('FL', 'FR'), ('SL', 'SR'), ('BL', 'BR'), ('TFL', 'TFR'), ('TBL', 'TBR')],
              'singles': ['FC', 'LFE'], 'ffmpeg': '7.1.4', 'system': '7.1.4'},
}

# What a source's own layout name (as FFprobe prints it) becomes: (IAMF layout, {IAMF channel: source channel} for the
# channels whose names differ). A 5.1 source whose rear pair is called "back" is stored as IAMF's surround pair; that is
# the usual 5.1 equivalence, and the Run Log says so.
SOURCE_LAYOUTS = {
    '5.1': ('5.1', {'SL': 'BL', 'SR': 'BR'}),
    '5.1(side)': ('5.1', {}),
    '7.1': ('7.1', {}),
    '3.1.2': ('3.1.2', {}),
    '5.1.2': ('5.1.2', {}),
    '5.1.4': ('5.1.4', {}),
    '7.1.2': ('7.1.2', {}),
    '7.1.4': ('7.1.4', {}),
}

# Why a source layout with a known name is not written (plain words, shown to the person).
UNSUPPORTED_LAYOUT_REASONS = {
    'mono': 'it is mono, so an IAMF copy would add nothing',
    'stereo': 'it is stereo, so an IAMF copy would add nothing',
    'quad': 'IAMF has no layout with four speakers like this one (and some quad tracks are really ambisonic sound, #335)',
    '6.1': 'IAMF has no 6.1 layout',
    '7.1(wide)': 'IAMF has no 7.1 layout with wide front speakers',
    'hexagonal': 'IAMF has no hexagonal layout',
}

# Codec names the IAMF copy cannot be made from, with the reason in words.
REFUSED_CODECS = {
    'mpegh_3d_audio': 'it is MPEG-H 3D audio, which only paid-licence decoders can read',
    'ac4': 'it is Dolby AC-4, which has no decoder this app is allowed to include',
    'apple_apac': 'it is Apple Spatial Audio (APAC), which is planned for a later build',
    'iamf': 'it is already IAMF',
}

# The wording shown for each kind of result (plan, "Wording"; D-082 pattern: the loss is stated first).
STATEMENT_EXACT = ('Converted to IAMF without any change to the sound: every channel is checked after writing and has to '
                   'match the original exactly.')
STATEMENT_OPUS = ('Converted to IAMF using Opus compression at {pair} kbit/s per speaker pair and {single} kbit/s per single '
                  'channel. Like any compressed audio this loses some detail; most listeners will not hear it. The '
                  'original is unchanged.')
STATEMENT_BED = ('This Dolby Atmos (or DTS:X) track keeps its height speakers and moving sounds in a part that no software '
                 'we are allowed to include can read. The new IAMF file holds only the track\'s 7.1 (or 5.1) speaker mix: '
                 'no height sound, and no sounds that move around you. It is less immersive than the original. The '
                 'original is unchanged.')


# Text safe to hand to FFmpeg's option syntax: commas, colons, bars, equals signs, quotes and backslashes are replaced by
# spaces, because each would end or split an option. Input: any text. Output: a short single-line text, never empty.
def safe_label(text):
    # Replace every character FFmpeg's option parser treats specially (and control characters) with a space.
    cleaned = re.sub(r'[,:|=\'"\\\[\]\x00-\x1f]', ' ', str(text or ''))
    # Collapse runs of spaces and trim, then cut to a length FFmpeg handles easily.
    cleaned = ' '.join(cleaned.split())[:100]
    # An empty label would leave the annotation without text, so a plain default stands in.
    return cleaned or 'IAMF'


# The channels of a layout in IAMF storage order (pairs first, then the singles). Input: an IAMF layout name. Output: list.
def layout_channels(layout):
    # Flatten the pairs, then add the singles.
    spec = LAYOUTS[layout]
    return [name for pair in spec['pairs'] for name in pair] + list(spec['singles'])


# The text FFprobe prints for the layer of a layout, for example 'FL+FR+SL+SR+FC+LFE'. Input: layout name. Output: text.
def layer_text(layout):
    # The channel names joined with plus signs, in storage order.
    return '+'.join(layout_channels(layout))


# The sound streams of a layout, in the order they must be written: each is a dict with the IAMF channels it holds, the
# source channels they come from and the FFmpeg `pan` filter that cuts them out of the source. Input: IAMF layout and the
# {IAMF channel: source channel} renames of the source. Output: list of dicts.
def substreams(layout, renames=None):
    # Renames default to none.
    renames = renames or {}
    # The groups in storage order: each pair, then each single channel on its own.
    groups = [list(pair) for pair in LAYOUTS[layout]['pairs']] + [[name] for name in LAYOUTS[layout]['singles']]
    # Build one entry per group.
    result = []
    for group in groups:
        # The names the source uses for these channels.
        source = [renames.get(name, name) for name in group]
        # pan relabels the output as stereo or mono whatever the source called the channels, which libopus requires.
        outputs = '|'.join(f'c{number}={name}' for number, name in enumerate(source))
        # 'stereo' for two channels, 'mono' for one.
        shape = 'stereo' if len(group) == 2 else 'mono'
        result.append({'channels': group, 'source': source, 'pan': f'pan={shape}|{outputs}'})
    return result


# Substreams of an ambisonic scene: one mono stream per channel (the mode that works with uncompressed PCM). Input: the
# order (1 to 3). Output: list of dicts shaped like `substreams`.
def scene_substreams(order):
    # (order + 1) squared channels, numbered from 0 (ACN order).
    count = (order + 1) ** 2
    # One mono stream per channel; FFmpeg names the source channels c0, c1 ... for an ambisonic layout.
    return [{'channels': [f'A{number}'], 'source': [f'c{number}'], 'pan': f'pan=mono|c0=c{number}'}
            for number in range(count)]


# Whether the track is a Dolby Atmos or DTS:X track whose objects cannot be read (only the speaker mix can).
# Input: an FFprobe stream. Output: 'Dolby Atmos', 'DTS:X' or None. DTS-UHD is not here: it is refused on its own.
def immersive_kind(stream):
    # The profile text FFprobe prints, lower case.
    profile = str(stream.get('profile') or '').casefold()
    # Dolby Atmos (TrueHD or E-AC-3 JOC) is named in the profile.
    if 'atmos' in profile:
        return 'Dolby Atmos'
    # DTS:X inside DTS-HD Master Audio is named "DTS-HD MA + DTS:X"; the UHD kind is tested before this is asked.
    if 'dts:x' in profile.replace(' ', ''):
        return 'DTS:X'
    return None


# Whether the track is DTS-UHD (DTS:X Profile 2), which is copy-only (D-310). One test for the whole app: dts_variant's, which
# reads the dtsx/dtsy tag.
def is_dts_uhd(stream):
    return dts_variant.is_dts_uhd(stream)


# The bit depth of the sound a source decodes to, as a number (0 when it cannot be told). Input: FFprobe stream.
def source_bits(stream):
    # The raw sample depth is the truest; the plain sample depth is next.
    for key in ('bits_per_raw_sample', 'bits_per_sample'):
        # Both come as text or numbers, sometimes '0'.
        try:
            value = int(stream.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if value:
            return value
    # A sample format name such as s16, s16p, s32, s32p, fltp tells the width.
    match = re.match(r's(\d+)', str(stream.get('sample_fmt') or ''))
    return int(match.group(1)) if match else 0


# What the sound is stored as. Inputs: whether the source is lossless, its bit depth and sample rate, the setting
# ('follow' keeps lossless as lossless and compressed as compressed; 'lossless' always stores lossless; 'lossy' always
# compresses), the lossy codec asked for ('opus' or 'aac') and whether AAC works on this FFmpeg. Output: a dict, or a dict
# with 'refusal' text when nothing can be written.
def choose_coding(lossless_source, bits, rate, setting='follow', lossy_codec='opus', aac_ok=False):
    # Unknown settings fall back to the safe default: follow the source.
    if setting not in ('follow', 'lossless', 'lossy'):
        setting = 'follow'
    # Whether the stored sound is to be lossless.
    lossless = {'follow': lossless_source, 'lossless': True, 'lossy': False}[setting]
    if lossless:
        # A rate IAMF players are not expected to handle is refused, not resampled (a change to the sound).
        if rate not in LOSSLESS_RATES:
            return {'refusal': f'its sample rate ({rate} Hz) is not one a lossless IAMF track uses (44.1, 48 or 96 kHz)'}
        # More than 24 bits cannot be stored exactly (24-bit is the most the writer is set up for).
        if bits > 24:
            return {'refusal': f'it has {bits}-bit sound, and only up to 24 bits can be stored exactly'}
        # 16 bits or less: FLAC. 24 bits (or a compressed source decoded to 24 bits): uncompressed PCM, because the
        # reference decoder crashes on 24-bit FLAC.
        if 0 < bits <= 16 and lossless_source:
            return {'codec': 'flac', 'encoder': 'flac', 'bits': 16, 'sample_fmt': 's16', 'rate': rate, 'lossless': True,
                    'label': '16-bit lossless (FLAC)'}
        return {'codec': 'pcm', 'encoder': 'pcm_s24le', 'bits': 24, 'sample_fmt': 's32', 'rate': rate, 'lossless': True,
                'label': '24-bit uncompressed'}
    # Lossy storage. AAC is possible only if FFmpeg's writer accepts it.
    if lossy_codec == 'aac':
        if not AAC_OFFERED:
            return {'refusal': 'AAC sound inside IAMF is not offered: the bundled checker cannot read AAC, so the file '
                               'could not be checked (D-312). Opus is the compressed choice'}
        if not aac_ok:
            return {'refusal': 'FFmpeg cannot write AAC sound inside an IAMF file (its writer stops with "Not yet '
                               'implemented in FFmpeg"), so Opus is the only compressed choice'}
        return {'codec': 'aac', 'encoder': 'aac', 'bits': 0, 'sample_fmt': 'fltp', 'rate': 48000 if rate not in (44100, 48000) else rate,
                'lossless': False, 'label': 'AAC compression'}
    return {'codec': 'opus', 'encoder': 'libopus', 'bits': 0, 'sample_fmt': 'flt', 'rate': OPUS_RATE, 'lossless': False,
            'label': 'Opus compression'}


# Tries AAC for real: one short IAMF file is written with FFmpeg's AAC encoder, and the answer is whether that worked and
# the file can be decoded. Input: the FFmpeg path. Output: True or False. Starts FFmpeg twice; writes only to a temp folder.
def aac_works(ffmpeg):
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        # The test file's path.
        target = os.path.join(folder, 'aac.mp4')
        # One stereo substream of silence, written exactly the way real files are.
        element = 'type=iamf_audio_element:id=1:st=0:audio_element_type=channel,layer=ch_layout=stereo'
        mix = ('type=iamf_mix_presentation:id=2:stg=0:annotations=en-us=t,submix=parameter_id=100:parameter_rate=48000:'
               'default_mix_gain=0.0|element=stg=0:parameter_id=101:parameter_rate=48000:default_mix_gain=0.0:'
               'annotations=en-us=t|layout=sound_system=stereo:integrated_loudness=-23:digital_peak=-3:true_peak=-3')
        made = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
                               '-t', '0.2', '-c:a', 'aac', '-stream_group', element, '-stream_group', mix, target],
                              capture_output=True, text=True)
        if made.returncode or not os.path.exists(target):
            return False
        # It must also read back.
        back = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', target, '-map', '0:a:0', '-f', 'null', '-'],
                              capture_output=True, text=True)
        return back.returncode == 0


# Loudness numbers for a mix (never below the format's limits). Input: a number or None. Output: a number.
def clamp_loudness(value):
    # No measurement, silence or not-a-number: the lowest value the format holds.
    if value is None or math.isnan(value) or math.isinf(value) and value < 0:
        return -128.0
    # Very large: the highest value the format holds.
    return max(-128.0, min(127.0, value))


# Classify one audio track. Inputs: the FFprobe stream, and `facts` for what only the worker can say:
#   lossless (bool), ambisonic (bool), in_iamf (bool), auro ('holds', 'unchecked' or None), matrix (text or None, a
#   Pro Logic / Surround EX / Neo flag found in the sound), setting, lossy_codec, aac_ok, approximate (bool, whether the
#   speaker-mix-only copy of Atmos and DTS:X is allowed).
# Output: {'ok': True, ...plan fields...} or {'ok': False, 'refusal': reason in plain words, 'track': number}. No side effects.
def classify_track(stream, facts):
    # The track number as the person counts SOUND tracks (from 1, picture and subtitle tracks not counted) for messages (D-398).
    # `facts` carries it when the caller knows the whole file; without it the stream's own place in the file is the best guess.
    number = int(facts.get('sound_number') or int(stream.get('index', 0)) + 1)
    # A refusal result for this track.
    def refuse(reason):
        return {'ok': False, 'track': stream['index'], 'refusal': f'sound track {number} cannot be converted: {reason}.'}
    # Already IAMF, or a codec with no lawful decoder.
    if facts.get('in_iamf') or stream.get('codec_name') == 'iamf':
        return refuse(REFUSED_CODECS['iamf'])
    codec = stream.get('codec_name', '')
    if codec in REFUSED_CODECS:
        return refuse(REFUSED_CODECS[codec])
    if is_dts_uhd(stream):
        return refuse('it is DTS-UHD (DTS:X Profile 2), which is copy-only and is never converted (D-310)')
    # Auro-3D heights, or a track that could not be checked for them (D-012, D-069).
    if facts.get('auro') == 'holds':
        return refuse('it holds Auro-3D height sound, which only licensed Auro decoders can read (D-012)')
    if facts.get('auro') == 'unchecked':
        return refuse('it could not be checked for Auro-3D height sound, and unchecked tracks are protected (D-069)')
    # A flag IAMF cannot carry would be lost silently, so the job stops instead (D-155, D-082 pattern).
    if facts.get('matrix'):
        return refuse(f"it carries a {facts['matrix']} flag, which an IAMF file cannot hold")
    # Sample rate and depth.
    rate = int(stream.get('sample_rate') or 0)
    bits = source_bits(stream)
    layout_name = str(stream.get('channel_layout') or '')
    immersive = immersive_kind(stream)
    # The sound coding that the setting asks for.
    coding = choose_coding(bool(facts.get('lossless')), bits or 24, rate, facts.get('setting', 'follow'),
                           facts.get('lossy_codec', 'opus'), bool(facts.get('aac_ok')))
    if 'refusal' in coding:
        return refuse(coding['refusal'])
    # Ambisonic scene.
    if facts.get('ambisonic'):
        match = re.fullmatch(r'ambisonic (\d+)', layout_name)
        # 'ambisonic 1+stereo' (a scene plus a stereo track) and similar are not written.
        if not match:
            return refuse(f'its layout "{layout_name}" mixes an ambisonic scene with other channels')
        order = int(match.group(1))
        if order < 1 or order > MAX_AMBISONIC_ORDER:
            return refuse(f'it is ambisonic of order {order}, and only orders 1 to {MAX_AMBISONIC_ORDER} fit (#350)')
        parts = scene_substreams(order)
        layout = f'ambisonic {order}'
        renames = {}
        scene = True
    else:
        scene = False
        # A layout IAMF names, possibly under another channel naming.
        if layout_name in SOURCE_LAYOUTS:
            layout, renames = SOURCE_LAYOUTS[layout_name]
            parts = substreams(layout, renames)
        elif layout_name in UNSUPPORTED_LAYOUT_REASONS:
            return refuse(UNSUPPORTED_LAYOUT_REASONS[layout_name])
        elif not layout_name or layout_name == 'unknown' or re.fullmatch(r'\d+ channels', layout_name):
            # Unlabelled channels are never guessed (D-109).
            return refuse(f'its {stream.get("channels", "?")} channels are not labelled with speaker positions, and '
                          'speakers are never guessed (D-109)')
        else:
            return refuse(f'IAMF has no layout for "{layout_name}" in this build')
    # Speaker mix only for Atmos and DTS:X.
    approximate = immersive is not None
    if approximate and not facts.get('approximate'):
        return refuse(f'it is {immersive}, whose height speakers and moving sounds cannot be read; only a labelled '
                      '"speaker mix only" copy is possible, and that is not switched on')
    # The kind of result: approximate beats small loss beats exact.
    loss = not coding['lossless']
    kind = 'approximate' if approximate else ('small loss' if loss else 'exact')
    # The statement shown before running.
    if approximate:
        statement = STATEMENT_BED
        label = f'{layout} speaker mix from {immersive} (approximate)'
    elif loss:
        statement = STATEMENT_OPUS.format(pair=opus_rates()[0], single=opus_rates()[1])
        label = f'{layout} IAMF copy'
    else:
        statement = STATEMENT_EXACT
        label = f'{layout} IAMF copy'
    return {'ok': True, 'track': stream['index'], 'kind': kind, 'approximate': approximate, 'immersive': immersive,
            'layout': layout, 'scene': scene, 'renames': renames, 'substreams': parts, 'coding': coding,
            'sourceRate': rate, 'sourceBits': bits, 'channels': int(stream.get('channels') or 0),
            'statement': statement, 'label': label, 'soundTrack': number,
            'renamed': bool(renames), 'sourceLayout': layout_name}


# The tag names (any letter case, with or without the MeedyaMeta: prefix) that mark a sound track as the original-language one.
ORIGINAL_MARK_NAMES = ('original', 'isoriginal', 'flag_original', 'flagoriginal')
# Short names for the sound codecs, for the Run Log line. Anything else is shown in capitals.
CODEC_WORDS = {'truehd': 'TrueHD', 'mlp': 'MLP', 'flac': 'FLAC', 'alac': 'ALAC', 'ac3': 'Dolby Digital',
               'eac3': 'Dolby Digital Plus', 'dts': 'DTS', 'aac': 'AAC', 'opus': 'Opus', 'pcm_s24le': 'PCM',
               'pcm_s16le': 'PCM', 'pcm_s32le': 'PCM'}


# Whether a sound track carries the "original language" mark: FFprobe's original flag, or the MeedyaMeta track mark as a tag.
def has_original_mark(stream):
    # The flag FFprobe reports for the original-content mark.
    if (stream.get('disposition') or {}).get('original'):
        return True
    # The same mark written as a tag, read in any letter case and with or without the MeedyaMeta: prefix.
    for key, value in (stream.get('tags') or {}).items():
        if (str(key).casefold().removeprefix('meedyameta:') in ORIGINAL_MARK_NAMES
                and str(value).strip().casefold() in ('y', 'yes', 'true', '1')):
            return True
    return False


# The language code of a sound track, lower case, or 'und' when it has none.
def track_language(stream):
    return str((stream.get('tags') or {}).get('language') or 'und').strip().casefold() or 'und'


# The main (original) language of a file and how it was found. Input: every sound track of the file. Output: (language,
# reason word) where the reason is 'original' (a track carries the original mark), 'main' (the default track's language,
# or the first track's when none is default) or (None, None) for a file with no sound. No side effects.
def main_language(streams):
    if not streams:
        return None, None
    # First the track marked as the original.
    for stream in streams:
        if has_original_mark(stream):
            return track_language(stream), 'original'
    # Then the default sound track, or the first sound track when none is the default.
    for stream in streams:
        if (stream.get('disposition') or {}).get('default'):
            return track_language(stream), 'main'
    return track_language(streams[0]), 'main'


# The words naming a chosen track in the Run Log, e.g. 'IAMF track: English 5.1 TrueHD (original language, lossless)'.
# Inputs: the plan, the stream, the reason in words and a function turning a language code into a name (default: the code in
# capitals). Output: the line.
def choice_text(plan, stream, reason, language_name=None):
    code = track_language(stream)
    name = (language_name(code) if language_name else code.upper()) if code != 'und' else 'unknown language'
    codec = CODEC_WORDS.get(str(stream.get('codec_name') or ''), str(stream.get('codec_name') or 'sound').upper())
    kind = 'lossless' if plan['coding']['lossless'] else 'lossy'
    return f"IAMF track: {name} {plan['layout']} {codec} ({reason}, {kind})"


# Dispositions that say a sound track is not the main sound (commentary, description, karaoke and similar).
NON_MAIN_FLAGS = ('comment', 'commentary', 'descriptions', 'visual_impaired', 'hearing_impaired', 'karaoke', 'lyrics',
                  'clean_effects', 'captions', 'forced')


# Whether a sound track has the main role: none of the non-main flags is set on it.
def is_main_role(stream):
    return not any((stream.get('disposition') or {}).get(flag) for flag in NON_MAIN_FLAGS)


# The source bit rate of a track in bits per second, 0 when unknown.
def source_bit_rate(stream):
    try:
        return int(stream.get('bit_rate') or 0)
    except (TypeError, ValueError):
        return 0


# The track an IAMF copy would come from, and every refusal. Inputs: the probe's audio streams as a list of
# (stream, facts) pairs (see classify_track), and optionally a function turning a language code into a name. Output:
# {'available': bool, 'chosen': plan or None, 'refusals': [text, ...], 'why': plain-words line or None}.
# Only tracks classify_track accepts can be chosen (D-309). The choice (D-392): the main or original language first (the
# track marked original, else the default track's language, else the first track's); inside it a lossless track before a lossy
# one, spatial sound before plain layouts, then the most channels, then (lossy only) the highest bit rate, then the earliest track. With no usable track in that language the other languages are used
# in the same order and `why` says so. Exactly one track is chosen. No side effects.
def choose_track(candidates, language_name=None):
    # Only main sound tracks are candidates (D-393): commentary, audio description and the like are never chosen.
    # (Their sound-track numbers, as people count them, are given by the caller in the facts; see classify_track.)
    side = [int(facts.get('sound_number') or stream['index'] + 1) for stream, facts in candidates if not is_main_role(stream)]
    main_pairs = [(stream, facts) for stream, facts in candidates if is_main_role(stream)]
    # Classify each track.
    results = [classify_track(stream, facts) for stream, facts in main_pairs]
    good = [item for item in results if item['ok']]
    refusals = [item['refusal'] for item in results if not item['ok']]
    refusals += [f'sound track {number} is not a main sound track (commentary, description or similar), so it is not used.'
                 for number in side]
    if not good:
        return {'available': False, 'chosen': None, 'refusals': refusals, 'why': None}
    streams = {stream['index']: stream for stream, _ in main_pairs}
    # The main language comes from every sound track, including ones that cannot be converted.
    language, how = main_language([stream for stream, _ in main_pairs])
    # Lossless before lossy; then spatial sound (Atmos, DTS:X, ambisonic) before plain speaker layouts; then the most
    # channels; for lossy sound the highest source bit rate; then the earliest track (D-393).
    rank = lambda item: (item['coding']['lossless'], bool(item['immersive'] or item['scene']), item['channels'],
                         0 if item['coding']['lossless'] else source_bit_rate(streams[item['track']]), -item['track'])
    # The tracks IAMF can use that are in the main language.
    inside = [item for item in good if track_language(streams[item['track']]) == language]
    if inside:
        best = max(inside, key=rank)
        reason = 'original language' if how == 'original' else 'main language'
    else:
        best = max(good, key=rank)
        reason = 'no usable track in the main language, so another language was used'
    return {'available': True, 'chosen': best, 'refusals': refusals,
            'why': choice_text(best, streams[best['track']], reason, language_name)}


# Rough size of the finished file in bytes. Inputs: a plan, the duration in seconds. Output: integer. No side effects.
def estimated_bytes(plan, seconds):
    # Count of channels in all substreams.
    channels = sum(len(part['channels']) for part in plan['substreams'])
    coding = plan['coding']
    if coding['codec'] == 'pcm':
        rate = coding['rate']
        return int(channels * 3 * rate * seconds)
    if coding['codec'] == 'flac':
        # FLAC of music is about 60 percent of the uncompressed size; the larger figure is the safe one for free space.
        return int(channels * 2 * coding['rate'] * seconds)
    # Opus: kilobits per second per stream, to bytes.
    pairs = sum(1 for part in plan['substreams'] if len(part['channels']) == 2)
    singles = len(plan['substreams']) - pairs
    pair_rate, single_rate = opus_rates()
    return int((pairs * pair_rate + singles * single_rate) * 125 * seconds)


# The tracks of a probe that are audio, with the stream dictionaries, in file order. Input: FFprobe dict. Output: list.
def audio_streams(movie):
    return [stream for stream in movie.get('streams', []) if stream.get('codec_type') == 'audio']


# The IAMF parts of an FFmpeg command, written so the first IAMF stream can sit at any output position (the "with movie" form,
# D-309, #345). Inputs: a plan from classify_track, the loudness values, `first` (the output position of the first IAMF sound
# stream: 0 when the file holds only IAMF, the number of the movie's own tracks otherwise) and `source_input` (the FFmpeg
# input number the sound is cut from). Output: a dict of argument lists: 'filter' (the -filter_complex pair), 'maps' (one
# -map per IAMF stream), 'codecs' (how each is stored), 'groups' (the audio element, the mix presentation and the substream
# numbers). No side effects.
def iamf_arguments(plan, loudness, first=0, source_input=0):
    coding = plan['coding']
    parts = plan['substreams']
    rate = coding['rate']
    # One filter chain per substream: cut the channels out, and for a compressed codec put them at 48 kHz.
    chains = []
    for number, part in enumerate(parts):
        chain = f"[{source_input}:{plan['track']}]{part['pan']}"
        # Opus needs 48 kHz; a lossless copy keeps the source rate.
        if coding['codec'] in ('opus', 'aac') and plan['sourceRate'] != rate:
            chain += f',aresample={rate}'
        chains.append(f'{chain}[s{number}]')
    maps = []
    for number in range(len(parts)):
        maps += ['-map', f'[s{number}]']
    codecs = []
    if first == 0:
        # The plain form: every output stream is IAMF sound, so the audio-relative options are exact.
        codecs += ['-c:a', coding['encoder']]
        if coding['codec'] == 'flac':
            codecs += ['-sample_fmt', 's16']
        elif coding['codec'] == 'opus':
            # True variable bit rate (not constant, not constrained) at the chosen level (D-385), with different target
            # rates for pairs and single channels.
            codecs += ['-vbr', 'on']
            for number, part in enumerate(parts):
                kbps = opus_rates()[0] if len(part['channels']) == 2 else opus_rates()[1]
                codecs += [f'-b:a:{number}', f'{kbps}k']
    else:
        # The movie's own tracks come first and are copied, so each IAMF stream is named by its output position.
        for number, part in enumerate(parts):
            position = first + number
            codecs += [f'-c:{position}', coding['encoder']]
            if coding['codec'] == 'flac':
                codecs += [f'-sample_fmt:{position}', 's16']
            elif coding['codec'] == 'opus':
                kbps = opus_rates()[0] if len(part['channels']) == 2 else opus_rates()[1]
                codecs += [f'-vbr:{position}', 'on', f'-b:{position}', f'{kbps}k']
            # An IAMF stream is never the default sound of the movie.
            codecs += [f'-disposition:{position}', '0']
    # The audio element lists its substreams by output position.
    streams = ':'.join(f'st={first + number}' for number in range(len(parts)))
    if plan['scene']:
        element = (f"type=iamf_audio_element:id=1:{streams}:audio_element_type=scene,"
                   f"layer=ch_layout={plan['layout']}:ambisonics_mode=mono")
    else:
        element = (f"type=iamf_audio_element:id=1:{streams}:audio_element_type=channel,"
                   f"layer=ch_layout={LAYOUTS[plan['layout']]['ffmpeg']}")
    label = safe_label(plan['label'])
    def loud(entry):
        # The three measured numbers of one layout.
        text = (f"integrated_loudness={clamp_loudness(entry['integrated']):.2f}:"
                f"digital_peak={clamp_loudness(entry['sample_peak']):.2f}:true_peak={clamp_loudness(entry['true_peak']):.2f}")
        # The source's dialogue level (only when it has a real one) goes in the optional dialogue-anchored loudness field (#561).
        if loudness.get('dialogue') is not None:
            text += f":dialog_anchored_loudness={loudness['dialogue']:.2f}"
        return text
    layouts = f"layout=sound_system=stereo:{loud(loudness['stereo'])}"
    if not plan['scene']:
        layouts += f"|layout=sound_system={LAYOUTS[plan['layout']]['system']}:{loud(loudness['native'])}"
    mix = (f"type=iamf_mix_presentation:id=2:stg=0:annotations=en-us={label},"
           f"submix=parameter_id=100:parameter_rate={rate}:default_mix_gain=0.0|"
           f"element=stg=0:parameter_id=101:parameter_rate={rate}:default_mix_gain=0.0:annotations=en-us=Bed|{layouts}")
    groups = ['-stream_group', element, '-stream_group', mix]
    for number in range(len(parts)):
        # Output position : the substream's own number (always counted from 0).
        groups += ['-streamid', f'{first + number}:{number}']
    return {'filter': ['-filter_complex', ';'.join(chains)], 'maps': maps, 'codecs': codecs, 'groups': groups}


# The command that writes the IAMF file. Inputs: the FFmpeg path, source path, a plan from classify_track, the destination
# path, the loudness values {'stereo': {...}, 'native': {...}} from `measure_loudness`, and `movie_tracks`: None for an
# IAMF-only file, or the list of the source's own stream numbers to copy FIRST (the picture and the original sound). That is
# the "with movie" form: the IAMF sound comes last and is not the default, inside one new MP4; the source is never changed
# (D-309, D-331). Output: list of text arguments. No side effects. The IAMF streams are written in the order of
# `plan['substreams']`.
def build_command(ffmpeg, source, plan, destination, loudness, movie_tracks=None):
    first = len(movie_tracks or [])
    pieces = iamf_arguments(plan, loudness, first)
    command = [ffmpeg, '-v', 'error', '-nostdin', '-y', '-i', str(source), *pieces['filter']]
    for stream in movie_tracks or []:
        command += ['-map', f'0:{stream}']
    command += pieces['maps']
    if first:
        command += ['-c', 'copy']
    command += pieces['codecs'] + pieces['groups']
    # Tags of the source go with the sound (pictures are not carried). Chapters are NOT carried: FFmpeg 9.1 writes them as an
    # extra chapter track, and an MP4 holding both that track and an IAMF group cannot be read back at all (measured: "Referenced
    # QT chapter track not found", a length of 0 samples). The film keeps its chapters; the sound-only copy has none.
    command += ['-map_metadata', '0', '-map_chapters', '-1', '-movflags', '+faststart', str(destination)]
    return command


# The command that makes a TEMPORARY IAMF-only copy of the IAMF streams of a finished movie, with the groups written again, for
# the reference decoder, which reads only the first sound track of an MP4 (measured in H0). The movie is never changed.
# Inputs: FFmpeg path, the finished movie, the plan, the loudness values (None: neutral ones, which do not change the sound),
# the number of the first IAMF stream and the copy's path. Output: argument list. No side effects.
def extract_command(ffmpeg, finished, plan, loudness, first, destination):
    neutral = {'integrated': -20.0, 'sample_peak': -6.0, 'true_peak': -6.0}
    values = loudness or {'stereo': neutral, 'native': neutral}
    pieces = iamf_arguments(plan, values, 0)
    command = [ffmpeg, '-v', 'error', '-nostdin', '-y', '-i', str(finished)]
    for number in range(len(plan['substreams'])):
        command += ['-map', f'0:{first + number}']
    return command + ['-c', 'copy'] + pieces['groups'] + ['-movflags', '+faststart', str(destination)]


# --- Loudness -------------------------------------------------------------------------------------------------------

# Weights used to fold a layout into a stereo mix that is only measured, never stored: front pair 1, centre and surround
# pairs 0.7071, height pairs 0.5; the low-frequency channel is left out, as loudness rules do.
STEREO_WEIGHTS = {'FL': 1.0, 'FR': 1.0, 'FC': 0.7071, 'SL': 0.7071, 'SR': 0.7071, 'BL': 0.7071, 'BR': 0.7071,
                  'TFL': 0.5, 'TFR': 0.5, 'TBL': 0.5, 'TBR': 0.5}


# The filter that turns the source into a stereo mix for measuring. Input: a plan. Output: filter text.
def stereo_measure_filter(plan):
    # A first-order stereo decode of an ambisonic scene (channels in ACN order: W, Y, Z, X).
    if plan['scene']:
        return 'pan=stereo|c0=0.7071*c0+0.5*c1+0.5*c3|c1=0.7071*c0-0.5*c1+0.5*c3'
    # The renames turn IAMF names into the source's own names.
    renames = plan['renames']
    left, right = [], []
    for name in layout_channels(plan['layout']):
        weight = STEREO_WEIGHTS.get(name)
        if weight is None:
            continue
        source = renames.get(name, name)
        # Left-side channels go to the left, right-side to the right, the centre to both.
        if name in ('FC',):
            left.append(f'{weight}*{source}')
            right.append(f'{weight}*{source}')
        elif name.endswith('L'):
            left.append(f'{weight}*{source}')
        else:
            right.append(f'{weight}*{source}')
    return f"pan=stereo|c0={'+'.join(left)}|c1={'+'.join(right)}"


# The command that measures loudness. Inputs: FFmpeg path, source, the track number, an optional filter text (None for the
# source's own layout). Output: argument list.
def loudness_command(ffmpeg, source, track, audio_filter=None):
    # ebur128 reports integrated loudness, sample peak and true peak in its summary on the error output.
    chain = ('' if not audio_filter else audio_filter + ',') + 'ebur128=peak=sample+true:framelog=quiet'
    return [ffmpeg, '-nostats', '-nostdin', '-v', 'info', '-i', str(source), '-map', f'0:{track}', '-vn', '-af', chain,
            '-f', 'null', '-']


# Reads the numbers from ebur128's summary text. Input: the text. Output: {'integrated', 'sample_peak', 'true_peak'}, each
# a number or None when missing or silent. No side effects.
def parse_loudness(text):
    # The summary is the last block; one number per heading.
    def find(pattern):
        found = re.findall(pattern, text)
        if not found:
            return None
        value = found[-1]
        return None if value.lower().endswith('inf') else float(value)
    return {'integrated': find(r'I:\s+(-?(?:[\d.]+|inf)) LUFS'),
            'sample_peak': find(r'Sample peak:\s+Peak:\s+(-?(?:[\d.]+|inf)) dBFS'),
            'true_peak': find(r'True peak:\s+Peak:\s+(-?(?:[\d.]+|inf)) dBFS')}


# Measure both mixes. Inputs: FFmpeg path, source, a plan. Output: {'stereo': {...}, 'native': {...}}. Runs FFmpeg twice
# (twice reading the whole track, which is why the app shows progress for it).
def measure_loudness(ffmpeg, source, plan):
    results = {}
    for key, audio_filter in (('stereo', stereo_measure_filter(plan)), ('native', None)):
        # A scene has no speaker layout to measure natively, so its native entry is the stereo one.
        if key == 'native' and plan['scene']:
            results[key] = results['stereo']
            continue
        done = subprocess.run(loudness_command(ffmpeg, source, plan['track'], audio_filter), capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError('The loudness of the sound could not be measured: ' + done.stderr.strip()[-300:])
        results[key] = parse_loudness(done.stderr)
    return results


# --- The source's dialogue level (#561, D-387) ---------------------------------------------------------------------------

# The dialogue level a Dolby Digital, Digital Plus or TrueHD track states about itself ("dialnorm"), from MediaInfo's JSON.
# Inputs: MediaInfo's JSON as a dict, and the number of the sound track counted from 0 among the sound tracks. Output:
# (value, reason): a whole number of dB from -30 to -1 when the track states a real, steady one; otherwise None and a plain
# reason (no value, -31 which means "never set", or a value that changes). No side effects.
def parse_dialnorm(info, ordinal, stream=None):
    # The sound tracks, in file order.
    tracks = [item for item in (info.get('media') or {}).get('track', []) if item.get('@type') == 'Audio']
    # The track is found by its own track ID first, never by its place among the others (D-398): MediaInfo and FFprobe may list
    # the sound tracks in a different order. Without an ID the track's place in the whole file (MediaInfo's StreamOrder, which
    # FFprobe's own number matches) is used, and the place among the sound tracks only when the stream is not known.
    found = None
    if stream is not None:
        # FFprobe writes the container's track ID as text such as '0x2' (MP4); Matroska files give none.
        wanted = None
        try:
            wanted = int(str(stream.get('id')), 0) if stream.get('id') not in (None, 'N/A') else None
        except ValueError:
            wanted = None
        # Match on the first number in a MediaInfo ID field ('2' or '2-1' both mean track 2).
        def number_of(value):
            digits = re.match(r'\d+', str(value or ''))
            return int(digits.group()) if digits else None
        by_id = [item for item in tracks if wanted is not None and number_of(item.get('ID')) == wanted]
        by_order = [item for item in tracks if number_of(item.get('StreamOrder')) == stream.get('index')]
        # An ID that names exactly one track wins; then the place in the file; a track nobody names is not guessed.
        found = (by_id or by_order or [None])[0] if (len(by_id) <= 1 and len(by_order) <= 1) else None
        if found is None:
            return None, 'MediaInfo did not list this sound track'
    elif ordinal < 0 or ordinal >= len(tracks):
        return None, 'MediaInfo did not list this sound track'
    else:
        found = tracks[ordinal]
    extra = found.get('extra') or {}
    raw = extra.get('dialnorm')
    # DTS has no such value in MediaInfo, and plain TrueHD showed none either.
    if raw is None:
        return None, 'the track states no dialogue normalisation'
    try:
        value = int(float(raw))
        lowest = int(float(extra.get('dialnorm_Minimum', raw)))
        average = float(extra.get('dialnorm_Average', raw))
    except (TypeError, ValueError):
        return None, 'the dialogue normalisation could not be read'
    # -31 is the "not set" default and is never copied.
    if value <= -31 or value >= 0:
        return None, 'the dialogue normalisation is -31 dB, which means it was never set'
    # A value that changes along the track is not one dialogue level.
    if lowest != value or abs(average - value) > 0.01:
        return None, 'the dialogue normalisation changes along the track'
    return float(value), ''


# Reads the chosen track's dialogue level into the loudness dict and says what was done in one plain line for the Run Log.
# Inputs: the loudness dict (changed in place: 'dialogue' becomes a number or None), the MediaInfo program path, the source,
# the source's probe dict and the plan. Output: the Run Log line. Runs MediaInfo once; any failure only means "no value", so
# the copy is still made with the measured numbers.
def add_dialogue_level(loudness, mediainfo, source, movie, plan):
    # The track's place among the sound tracks (used only when the stream itself cannot be matched by its ID) and the stream.
    ordinal = [stream['index'] for stream in audio_streams(movie)].index(plan['track'])
    chosen = audio_streams(movie)[ordinal]
    # A missing MediaInfo only means no dialogue level is copied (D-398); `mediainfo` is None then.
    if not mediainfo:
        # Say why in the Run Log line.
        value, reason = None, 'MediaInfo is not available'
    else:
        try:
            done = subprocess.run([mediainfo, '--Output=JSON', str(source)], capture_output=True, text=True, errors='replace',
                                  timeout=300)
            if done.returncode:
                value, reason = None, 'MediaInfo could not read the file'
            else:
                value, reason = parse_dialnorm(json.loads(done.stdout), ordinal, chosen)
        except (OSError, subprocess.SubprocessError, ValueError):
            value, reason = None, 'MediaInfo could not read the file'
    loudness['dialogue'] = value
    measured = f"IAMF loudness: measured {loudness['stereo']['integrated']} LKFS integrated"
    if value is None:
        return f'{measured}; no dialogue level was copied ({reason}).'
    return f"{measured}; dialogue level {value:g} LKFS copied from the source's dialogue normalisation."


# --- Checking --------------------------------------------------------------------------------------------------------

# Where the bundled reference decoder sits: Contents/MacOS/iamfdec, beside the other bundled programs (the same place
# `tool('mediainfo')` looks). This module lives in Contents/Resources, so the folder above it is Contents. Output: a path (text).
def bundled_decoder():
    return str(Path(__file__).resolve().parent.parent / 'MacOS' / DECODER_NAME)


# Whether this module runs from inside the finished app (Contents/Resources of a .app folder). The shipped worker then ignores
# MEEDYA_IAMFDEC, which is a developer and test override only (#502): a stray environment variable must never swap the
# checker that D-309 requires for something else.
def inside_app():
    return '.app/Contents/' in str(Path(__file__).resolve())


# The reference decoder (libiamf's iamfdec, built without AAC), when one can be found. MEEDYA_IAMFDEC (tests and developer
# runs from the source folder only, never inside the app) wins; then the extra places given; with none given, the copy
# bundled in the app. Inputs: an environment dict, and a list of other places to look. Output: the path, or None. No side effects.
def reference_decoder(environment=None, extra=None):
    environment = os.environ if environment is None else environment
    extra = (bundled_decoder(),) if extra is None else extra
    override = None if inside_app() else environment.get(REFERENCE_ENVIRONMENT)
    for candidate in [override, *extra]:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# What the decoder says it can read, from its own `codec capability:` line. Input: the decoder's output text. Output: the
# list of codec words (for example ['iamf.005.005.ipcm', 'iamf.005.005.Opus', 'iamf.005.005.fLaC']), or None when the line is
# missing. No side effects.
def decoder_capability(text):
    match = re.search(r'codec capability:\s*(\S+)', text)
    return match.group(1).split(';') if match else None


# Whether a decoder file is the build this app expects: it runs, reports what it can read, can read Opus, FLAC and PCM, and
# has NO AAC (an `mp4a` word would mean a different build, one this module's rules were not measured on). The decoder is
# asked to open a file that is not there, which still makes it print the line. Input: the decoder path. Output: bool.
# Runs the decoder for a moment.
def decoder_self_report_ok(decoder):
    try:
        done = subprocess.run([decoder, '-i1', '-o1', os.devnull], capture_output=True, text=True, errors='replace',
                              timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    words = decoder_capability(done.stdout + done.stderr)
    if not words:
        return False
    joined = ' '.join(words)
    return 'mp4a' not in joined.casefold() and 'Opus' in joined and 'fLaC' in joined and 'ipcm' in joined


# Answers of `decoder_self_report_ok`, kept for the life of the worker: {(path, modification time, size): bool}.
_SELF_REPORTS = {}


# The reference decoder that may be used to check files: found AND its self-report is the expected one (capability word
# `iamf-check`). Inputs as `reference_decoder`. Output: the path, or None.
def checked_decoder(environment=None, extra=None):
    decoder = reference_decoder(environment, extra)
    if not decoder:
        return None
    status = os.stat(decoder)
    key = (decoder, status.st_mtime_ns, status.st_size)
    if key not in _SELF_REPORTS:
        _SELF_REPORTS[key] = decoder_self_report_ok(decoder)
    return decoder if _SELF_REPORTS[key] else None


# The command that decodes a file with the reference decoder to a 24-bit WAV. Inputs: decoder path, the IAMF file, the output
# WAV (a SHORT name: the decoder cuts longer paths at 128 bytes), the decoder's speaker-system number and the sample rate.
# Output: arguments. The spellings are the decoder's own and were measured: `-s` takes its number attached (-s1; "-s 1"
# silently gives two channels), while `-d` takes its number as the next argument ("-d24" gives 16-bit sound).
def reference_command(decoder, iamf_file, output_wav, layout_id, rate):
    return [decoder, '-i1', '-o3', str(output_wav), f'-s{layout_id}', '-r', str(rate), '-d', '24', '-disable_limiter',
            str(iamf_file)]


# The plan of checks for one finished file, as plain data the worker can show and the tests can read. Inputs: a plan from
# classify_track and the reference decoder path (or None). Output: dict with 'steps' (names, in order), 'reference'
# (bool) and 'method' (the sentence the Run Log gets about which checker ran). No side effects.
def check_plan(plan, decoder=None):
    steps = ['structure']
    steps += [f'substream {number + 1}' for number in range(len(plan['substreams']))]
    if decoder:
        steps.append('reference decoder')
    method = ('read back with the app\'s own check and the reference IAMF decoder' if decoder
              else 'read back with the app\'s own check only; the reference IAMF decoder was not available')
    return {'steps': steps, 'reference': bool(decoder), 'method': method}


# Problems with the structure of a finished file. Inputs: FFprobe's JSON of the new file, the plan and `first`, the number of
# the first IAMF stream (0 for an IAMF-only file; more when the IAMF sound sits inside a movie, where it must be the LAST
# sound and never the default). Output: list of plain sentences (empty when it is right). No side effects.
def structure_problems(movie, plan, first=0):
    problems = []
    groups = movie.get('stream_groups', [])
    elements = [g for g in groups if 'audio element' in str(g.get('type', '')).casefold()]
    mixes = [g for g in groups if 'mix presentation' in str(g.get('type', '')).casefold()]
    if len(elements) != 1 or len(mixes) != 1:
        return [f'the file holds {len(elements)} audio elements and {len(mixes)} mix presentations instead of one of each']
    # The streams in the audio element, in order.
    streams = elements[0].get('streams') or []
    expected = plan['substreams']
    if len(streams) != len(expected):
        problems.append(f'the file holds {len(streams)} sound streams instead of {len(expected)}')
    elif (all('index' in found for found in streams)
          and [int(found['index']) for found in streams] != list(range(first, first + len(expected)))):
        problems.append(f'the IAMF sound streams are not the ones from number {first + 1} on')
    else:
        for number, (found, want) in enumerate(zip(streams, expected), 1):
            if int(found.get('channels') or 0) != len(want['channels']):
                problems.append(f'sound stream {number} has {found.get("channels")} channels instead of {len(want["channels"])}')
    # Inside a movie the IAMF sound never becomes the default sound, and no ordinary sound track may come after it.
    if first:
        listed = {int(stream.get('index', -1)): stream for stream in movie.get('streams', [])}
        for number in range(first, first + len(expected)):
            if int((listed.get(number, {}).get('disposition') or {}).get('default') or 0):
                problems.append('an IAMF sound stream is marked as the default sound')
                break
        if any(stream.get('codec_type') == 'audio' and int(stream.get('index', -1)) >= first + len(expected)
               for stream in movie.get('streams', [])):
            problems.append('an ordinary sound track comes after the IAMF sound')
    # The layer text FFmpeg describes (not present for scenes).
    if not plan['scene']:
        text = json.dumps(elements[0].get('components', []))
        want_layer = layer_text(plan['layout'])
        if want_layer not in text:
            problems.append(f'the speaker order is not {want_layer}')
    return problems


# FFprobe's JSON for a file, with stream groups. Input: the FFprobe path and file. Output: dict.
def read_file(ffprobe, path):
    done = subprocess.run([ffprobe, '-v', 'error', '-show_streams', '-show_stream_groups', '-of', 'json', str(path)],
                          capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError('The new IAMF file could not be read back: ' + done.stderr.strip()[-300:])
    return json.loads(done.stdout)


# The SHA-256 of a stream's decoded sound as 24-bit samples. Inputs: FFmpeg path, the input arguments (a list ending with
# the file), the stream map text and an optional filter. Output: the hash text, or raises RuntimeError.
def decoded_hash(ffmpeg, inputs, mapping, audio_filter=None):
    chain = ['-af', audio_filter] if audio_filter else []
    done = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', *inputs, '-map', mapping, *chain, '-c:a', 'pcm_s24le', '-f', 'hash',
                           '-hash', 'sha256', '-'], capture_output=True, text=True)
    if done.returncode or not done.stdout.startswith('SHA256='):
        raise RuntimeError('Decoding failed: ' + done.stderr.strip()[-300:])
    return done.stdout.strip()


# Samples and levels of a decoded stream. Output: ({'count': samples per channel, 'rms': [dB per channel]}).
def sound_stats(ffmpeg, inputs, mapping, audio_filter=None):
    chain = (audio_filter + ',') if audio_filter else ''
    done = subprocess.run([ffmpeg, '-nostats', '-nostdin', '-v', 'info', *inputs, '-map', mapping,
                           '-af', chain + 'astats=metadata=0:reset=0', '-f', 'null', '-'], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError('Decoding failed: ' + done.stderr.strip()[-300:])
    return parse_stats(done.stderr)


# Reads astats' text. Output: {'count': int, 'rms': [float per channel, -inf for silence]}.
def parse_stats(text):
    rms = []
    count = 0
    # Walk the lines: each 'Channel: n' block has an 'RMS level dB' line; the 'Overall' block has the sample count.
    section = None
    for line in text.splitlines():
        if re.search(r'\] Channel: \d+', line):
            section = 'channel'
        elif line.rstrip().endswith('] Overall'):
            section = 'overall'
        match = re.search(r'RMS level dB: (-?[\d.]+|-?inf)', line)
        if match and section == 'channel':
            rms.append(float(match.group(1)))
        match = re.search(r'Number of samples: (\d+)', line)
        if match and section == 'overall':
            count = int(match.group(1))
    return {'count': count, 'rms': rms}


# The reference decoder's answer for the IAMF sound inside a movie: the IAMF streams are copied into a temporary IAMF-only file
# beside the movie, the decoder is run on that, and the copy is deleted whatever happens. Inputs: as `reference_problems`, plus
# the number of the first IAMF stream, the loudness values (or None) and the function that runs the decoder. Output: list of
# problem sentences (empty when it is right). Writes and removes one temporary file.
def movie_reference_problems(decoder, finished, plan, ffmpeg, source, seconds, first, loudness, check):
    with tempfile.TemporaryDirectory(prefix='.meedya-iamf-', dir=str(Path(finished).parent)) as folder:
        copy = Path(folder) / 'iamf-only.mp4'
        done = subprocess.run(extract_command(ffmpeg, finished, plan, loudness, first, copy), capture_output=True, text=True)
        if done.returncode or not copy.is_file():
            return ['the IAMF sound could not be copied out of the movie for the decoder check: ' + done.stderr.strip()[-200:]]
        return check(decoder, copy, plan, ffmpeg, source, seconds)


# Checks one finished file against the source. Inputs: FFmpeg and FFprobe paths, the source file, the finished file and the
# plan, plus the reference decoder path (or None). Output: {'ok': bool, 'problems': [text], 'method': text, 'lines': [Run
# Log lines]}. Reads both files completely. Never changes either.
def verify_file(ffmpeg, ffprobe, source, finished, plan, decoder=None, reference_check=None, first=0, loudness=None):
    method = check_plan(plan, decoder)['method']
    movie = read_file(ffprobe, finished)
    problems = structure_problems(movie, plan, first)
    lines = []
    expected = plan['substreams']
    if not problems:
        samples = None
        for number, part in enumerate(expected):
            source_filter = part['pan']
            if plan['coding']['lossless']:
                # Exact: the decoded substream must hash the same as the same channels cut from the source.
                want = decoded_hash(ffmpeg, ['-i', str(source)], f"0:{plan['track']}", source_filter)
                found = decoded_hash(ffmpeg, ['-i', str(finished)], f'0:{first + number}')
                if want != found:
                    problems.append(f"{' and '.join(part['channels'])} read back differently from the original")
            else:
                problem = lossy_problem(ffmpeg, source, finished, plan, number, part, first)
                if problem:
                    problems.append(problem)
        lines.append('every channel was read back' + (' and matches the original exactly' if plan['coding']['lossless']
                                                       else ' and matches the original in level and length'))
    if decoder and not problems:
        # The real-decoder check (D-312). The length in seconds lets it check free space first; `reference_check` replaces it
        # in tests.
        seconds = max([float(item.get('duration') or 0) for item in movie.get('streams', [])] or [0.0])
        if first:
            # The decoder reads only the FIRST sound track of an MP4, so inside a movie it is given a temporary IAMF-only copy of
            # the IAMF streams (copied, groups written again), deleted afterwards. The movie itself is never changed.
            problems += movie_reference_problems(decoder, finished, plan, ffmpeg, source, seconds, first, loudness,
                                                 reference_check or reference_problems)
        else:
            problems += (reference_check or reference_problems)(decoder, finished, plan, ffmpeg, source, seconds)
    return {'ok': not problems, 'problems': problems, 'method': method, 'lines': lines}


# The checks for a compressed substream: same length and the same sound (difference well below the sound itself). Inputs
# as verify_file. Output: a problem sentence or None.
def lossy_problem(ffmpeg, source, finished, plan, number, part, first=0):
    names = ' and '.join(part['channels'])
    rate = plan['coding']['rate']
    # The source's channels at the stored rate.
    wanted = part['pan'] + (f',aresample={rate}' if plan['sourceRate'] != rate else '')
    base = sound_stats(ffmpeg, ['-i', str(source)], f"0:{plan['track']}", wanted)
    got = sound_stats(ffmpeg, ['-i', str(finished)], f'0:{first + number}')
    tolerance = 0 if plan['sourceRate'] == rate else 4
    if abs(base['count'] - got['count']) > tolerance:
        return f'{names} came back {got["count"]} samples long instead of {base["count"]}'
    # The difference between source and decoded sound, measured on a filter graph with both files as inputs.
    channels = len(part['channels'])
    outputs = [f'c{k}=c{k}' for k in range(channels)] + [f'c{channels + k}=c{k}-c{channels + k}' for k in range(channels)]
    # Both inputs are given the same plain layout name, because amerge refuses an input with none (seen after resampling).
    shape = 'stereo' if channels == 2 else 'mono'
    formats = f'aformat=sample_fmts=fltp:channel_layouts={shape}'
    graph = (f"[0:{plan['track']}]{wanted},{formats}[s];[1:{first + number}]{formats}[d];"
             f"[s][d]amerge=inputs=2,pan={2 * channels}c|{'|'.join(outputs)},astats=metadata=0:reset=0")
    done = subprocess.run([ffmpeg, '-nostats', '-nostdin', '-v', 'info', '-i', str(source), '-i', str(finished),
                           '-filter_complex', graph, '-f', 'null', '-'], capture_output=True, text=True)
    if done.returncode:
        return f'{names} could not be compared: {done.stderr.strip()[-200:]}'
    levels = parse_stats(done.stderr)['rms']
    if len(levels) != 2 * channels:
        return f'{names} could not be compared'
    for k in range(channels):
        sound, difference = levels[k], levels[channels + k]
        # A silent source channel must stay silent.
        if sound == float('-inf') or sound < -80:
            if difference > -60:
                return f'{names}: a silent channel did not stay silent'
        # Otherwise the difference has to be at least 3 dB below the sound; a swapped or empty channel is not.
        elif difference > sound - 3:
            return f'{names}: the sound came back different from the original'
    return None


# The number the decoder prints as "Get N samples" (sound samples per channel it wrote), or None when it never printed one.
# Input: the decoder's output text. Output: int or None. The decoder exits 0 even when it fails, so this line is the answer.
def decoder_samples(text):
    found = re.findall(r'Get (\d+) samples', text)
    return int(found[-1]) if found else None


# The real byte count of a WAV file's sound. The decoder writes the length as a 32-bit number, so for a long film (4 GiB or
# more) the header holds the true length modulo 2^32. Inputs: the length the header states, where the sound starts and the
# file's size. Output: the file's own length when the header is that length wrapped round, else the header's number.
def true_data_size(declared, offset, file_size):
    actual = max(0, file_size - offset)
    return actual if actual >= declared and (actual - declared) % (1 << 32) == 0 else declared


# The FFmpeg input arguments that read a decoder WAV as plain 24-bit sound with the header skipped, so a header whose length
# wrapped at 4 GiB cannot confuse FFmpeg. Input: the WAV path. Output: list of arguments ending in the input. Raises
# RuntimeError when the file has no readable header.
def wav_input_args(wav):
    info = wav_info(wav)
    if not info:
        raise RuntimeError('the reference decoder wrote a sound file that cannot be read')
    return ['-f', 's24le', '-ar', str(info['rate']), '-ac', str(info['channels']), '-skip_initial_bytes', str(info['offset']),
            '-i', str(wav)]


# What a WAV file's header says. Input: a path. Output: {'channels', 'rate', 'bits', 'data' (byte count of the sound),
# 'offset' (where the sound starts)} or None when it is not a readable WAV file. Reads only the headers.
def wav_info(path):
    info = {}
    try:
        with open(path, 'rb') as handle:
            head = handle.read(12)
            if head[:4] != b'RIFF' or head[8:12] != b'WAVE':
                return None
            while True:
                chunk = handle.read(8)
                if len(chunk) < 8:
                    return None
                name, size = chunk[:4], int.from_bytes(chunk[4:], 'little')
                if name == b'fmt ':
                    body = handle.read(size)
                    info = {'channels': int.from_bytes(body[2:4], 'little'), 'rate': int.from_bytes(body[4:8], 'little'),
                            'bits': int.from_bytes(body[14:16], 'little')}
                    handle.seek(size % 2, 1)
                elif name == b'data':
                    if not info:
                        return None
                    offset = handle.tell()
                    return dict(info, data=true_data_size(size, offset, os.path.getsize(path)), offset=offset)
                else:
                    handle.seek(size + size % 2, 1)
    except OSError:
        return None


# One hash per channel of a sound stream, from a single FFmpeg pass. Inputs: FFmpeg path, the file, the stream number in it
# and one FFmpeg filter per wanted channel (each cuts one channel out as mono, e.g. 'pan=mono|c0=FL'). Output: list of
# SHA-256 texts of the 24-bit samples, in the order of the filters. Raises RuntimeError when FFmpeg fails.
def channel_hashes(ffmpeg, path, stream_number, filters, input_args=None):
    count = len(filters)
    graph = f'[0:{stream_number}]asplit={count}' + ''.join(f'[a{k}]' for k in range(count))
    graph += ''.join(f';[a{k}]{text}[m{k}]' for k, text in enumerate(filters))
    maps = [item for k in range(count) for item in ('-map', f'[m{k}]')]
    done = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', *(input_args or ['-i', str(path)]), '-filter_complex', graph, *maps, '-c:a',
                           'pcm_s24le', '-f', 'streamhash', '-hash', 'sha256', '-'], capture_output=True, text=True)
    found = re.findall(r'^(\d+),\s*\d+,\s*([0-9a-f]{64})\s*$', done.stdout, re.M)
    if done.returncode or len(found) != count:
        raise RuntimeError('Decoding failed: ' + done.stderr.strip()[-300:])
    return [digest for _, digest in sorted(found, key=lambda item: int(item[0]))]


# The channels the reference decoder writes, in its own order, as IAMF channel names, and the source channel each one must
# equal. Inputs: a plan. Output: list of (IAMF name, source channel name). The order was measured on the real decoder
# (libiamf 2.0.1) by decoding files with a different tone on every channel: it is the ITU order, which for the 5.1 family is
# FL FR FC LFE SL SR (then heights) and for the 7.1 family is FL FR FC LFE SL SR BL BR (then heights).
def decoder_channels(plan):
    names = DECODER_CHANNEL_ORDER[plan['layout']]
    source = {}
    for part in plan['substreams']:
        source.update(zip(part['channels'], part['source']))
    return [(name, source[name]) for name in names]


# The number of samples per channel the source gives at the rate the file stores. Inputs: FFmpeg path, source, plan.
# Output: int. Reads the whole source once.
def expected_sample_count(ffmpeg, source, plan):
    rate = plan['coding']['rate']
    chain = 'pan=mono|c0=c0' + (f',aresample={rate}' if plan['sourceRate'] != rate else '')
    return sound_stats(ffmpeg, ['-i', str(source)], f"0:{plan['track']}", chain)['count']


# Compares the decoded WAV with the source for a compressed file: level and length, channel by channel. Inputs: FFmpeg path,
# source, the WAV, the plan, the decoder's own sample count. Output: list of problem sentences.
def compressed_reference_problems(ffmpeg, source, wav, plan, samples):
    problems = []
    rate = plan['coding']['rate']
    want = expected_sample_count(ffmpeg, source, plan)
    if abs(want - samples) > (0 if plan['sourceRate'] == rate else 4):
        return [f'the reference decoder gave {samples} samples instead of {want}']
    channels = decoder_channels(plan)
    count = len(channels)
    names = [name for name, _ in channels]
    # Source side: each channel cut out BY NAME as mono (pan with several named channels at once mixes them wrongly, measured),
    # at the stored rate, then joined in the decoder's order. Decoder side: the WAV as it is.
    resample = f',aresample={rate}' if plan['sourceRate'] != rate else ''
    graph = f"[0:{plan['track']}]asplit={count}" + ''.join(f'[a{k}]' for k in range(count))
    graph += ''.join(f';[a{k}]pan=mono|c0={origin}{resample},aformat=sample_fmts=fltp:channel_layouts=mono[s{k}]'
                     for k, (_, origin) in enumerate(channels))
    graph += ';' + ''.join(f'[s{k}]' for k in range(count)) + f'amerge=inputs={count}[s];[1:0]aformat=sample_fmts=fltp[d]'
    outputs = [f'c{k}=c{k}' for k in range(count)] + [f'c{count + k}=c{k}-c{count + k}' for k in range(count)]
    # "N channels" is spelled out because FFmpeg refuses the short form "20c".
    graph += f";[s][d]amerge=inputs=2,pan={2 * count} channels|{'|'.join(outputs)},astats=metadata=0:reset=0"
    done = subprocess.run([ffmpeg, '-nostats', '-nostdin', '-v', 'info', '-i', str(source), *wav_input_args(wav),
                           '-filter_complex', graph, '-f', 'null', '-'], capture_output=True, text=True)
    levels = parse_stats(done.stderr)['rms']
    if done.returncode or len(levels) != 2 * count:
        return ['the reference decoder\'s sound could not be compared: ' + done.stderr.strip()[-200:]]
    for k, name in enumerate(names):
        sound, difference = levels[k], levels[count + k]
        # A silent source channel must stay silent; any other must differ from the original by far less than its own level.
        if sound == float('-inf') or sound < -80:
            if difference > -60:
                problems.append(f'{name}: a silent channel did not stay silent in the reference decoder')
        elif difference > sound - 10:
            problems.append(f'{name}: the reference decoder played different sound from the original')
    return problems


# What the reference decoder's rendering of an ambisonic scene must show: the right length, and sound (when the source has
# any). The decoder renders a scene to speakers, so nothing more exact can be said. Inputs and output as above.
def scene_reference_problems(ffmpeg, source, wav, plan, samples):
    want = expected_sample_count(ffmpeg, source, plan)
    if abs(want - samples) > (0 if plan['sourceRate'] == plan['coding']['rate'] else 4):
        return [f'the reference decoder gave {samples} samples instead of {want}']
    heard = sound_stats(ffmpeg, wav_input_args(wav), '0:0')
    original = sound_stats(ffmpeg, ['-i', str(source)], f"0:{plan['track']}")
    loud = lambda stats: any(level > -80 for level in stats['rms'])
    if loud(original) and not loud(heard):
        return ['the reference decoder played the ambisonic scene as silence']
    return []


# Problems found by the reference decoder (D-312). It decodes the finished file to a 24-bit WAV, in the file's own speaker
# layout, and the WAV is compared with the source: bit for bit for lossless sound (each channel against the source channel of
# that name), level and length for Opus, and length and "not silent" for an ambisonic scene (a scene is rendered to speakers).
# Inputs: decoder path, the IAMF file, the plan, FFmpeg path, the source file, the length in seconds (to check free space
# first; 0 when unknown) and an optional timeout in seconds. Output: list of plain sentences, empty when it passed. Any
# failure to RUN the check (crash, no samples, time out, no space, unreadable output) is a problem too, so the job fails
# rather than saving a file that was not checked. The decoder exits 0 even on failure, so its "Get N samples" line and the
# WAV's size are read instead. It truncates output paths at 128 bytes, so it is run inside a fresh short-named folder with a
# one-word output name. The WAV is big and is deleted with the folder in every case.
def reference_problems(decoder, finished, plan, ffmpeg, source, seconds=0.0, timeout=None):
    layout_id = DECODER_SCENE_LAYOUT_ID if plan['scene'] else DECODER_LAYOUT_IDS.get(plan['layout'])
    if layout_id is None:
        return [f"the reference decoder cannot be told to use the {plan['layout']} layout, so the file could not be checked with it"]
    rate = plan['coding']['rate']
    # The decoded channel count: two for a scene (rendered to stereo), otherwise the layout's own.
    width = 2 if plan['scene'] else len(DECODER_CHANNEL_ORDER[plan['layout']])
    with tempfile.TemporaryDirectory(prefix='mm-') as folder:
        needed = int(seconds * rate * width * 3 * 1.02) + 20_000_000
        if seconds and shutil.disk_usage(folder).free < needed:
            return [f'the check with the reference decoder could not run: about {needed // 1_000_000 + 1} MB of free space is needed']
        wav = os.path.join(folder, CHECK_WAV_NAME)
        try:
            done = subprocess.run(reference_command(decoder, os.path.abspath(finished), CHECK_WAV_NAME, layout_id, rate), cwd=folder,
                                  capture_output=True, text=True, errors='replace',
                                  timeout=timeout or max(600, int(seconds * 2)))
        except subprocess.TimeoutExpired:
            return ['the reference IAMF decoder took too long, so the check could not run']
        except OSError as error:
            return [f'the reference IAMF decoder could not be started ({error}), so the check could not run']
        if done.returncode:
            return [f'the reference IAMF decoder stopped with an error (code {done.returncode}), so the check could not run']
        samples = decoder_samples(done.stdout + done.stderr)
        if not samples:
            return ['the reference IAMF decoder could not play the file: it wrote no sound']
        info = wav_info(wav)
        if (not info or info['channels'] != width or info['bits'] != 24 or info['rate'] != rate
                or info['data'] != samples * width * 3 or os.path.getsize(wav) < info['offset'] + info['data']):
            return ['the reference IAMF decoder wrote a sound file that does not match what it reported']
        try:
            if plan['scene']:
                return scene_reference_problems(ffmpeg, source, wav, plan, samples)
            if not plan['coding']['lossless']:
                return compressed_reference_problems(ffmpeg, source, wav, plan, samples)
            channels = decoder_channels(plan)
            want = channel_hashes(ffmpeg, source, plan['track'], [f'pan=mono|c0={origin}' for _, origin in channels])
            found = channel_hashes(ffmpeg, wav, 0, [f'pan=mono|c0=c{k}' for k in range(len(channels))], wav_input_args(wav))
        except RuntimeError as error:
            return [f'the reference decoder\'s sound could not be compared: {error}']
        return [f'{name} came back from the reference decoder different from the original'
                for (name, _), first, second in zip(channels, want, found) if first != second]


# The finished file's path beside the normal output: <name>_IAMF.mp4 in the same folder. Input: the source path. Output: str.
def output_path(source):
    base, _ = os.path.splitext(str(source))
    return base + OUTPUT_SUFFIX + OUTPUT_EXTENSION
