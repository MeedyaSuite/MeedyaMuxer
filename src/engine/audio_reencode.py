# Optional re-encode of Dolby sound tracks that use more data than they need (#512, D-323, D-327).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: src/engine/remux_helper.py uses this to say which tracks can be re-encoded (the app shows them in the per-file
# options), to build the FFmpeg options inside the same remux command (so sync is kept) and to check the written track
# afterwards. Nothing here ever decides by itself: a track is only re-encoded when the person chose it.
# Frame layouts follow ETSI TS 102 366 (AC-3, Annex D alternate syntax, Annex E for Dolby Digital Plus).
"""Rules, tables, Dolby header reading and checks for the optional sound re-encode. Everything is table-driven: to
offer another source format (DTS, for example) add its reader and a row to the tables; the rest follows."""
# subprocess runs ffprobe and ffmpeg without a shell (https://docs.python.org/3/library/subprocess.html).
import re
import subprocess

# Source codecs that can be re-encoded. 'dts' means plain core DTS only; the worker asks dts_variant which kind it is.
SOURCE_NAMES = {'ac3': 'Dolby Digital', 'eac3': 'Dolby Digital Plus', 'dts': 'DTS'}
# Target codecs, in the order the app lists them. DTS is never a target (D-327: FFmpeg's encoder is experimental).
TARGET_NAMES = {'ac3': 'Dolby Digital', 'eac3': 'Dolby Digital Plus', 'aac': 'AAC'}
# Dolby Digital's fixed table of bit rates (kb/s); the encoder silently changes anything else.
AC3_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640)
# Sample rates the encoders take; any other is not offered.
SAMPLE_RATES = (32000, 44100, 48000)
# Per target: channel bucket -> (default, choices), all in kb/s. Buckets: 1 mono, 2 stereo, 6 three to six channels.
# Tracks over six channels are in no bucket: FFmpeg drops channels silently, so they are never offered.
TABLE = {
    'ac3': {1: (96, (64, 80, 96, 112, 128, 160, 192)),
            2: (192, (96, 112, 128, 160, 192, 224, 256, 320, 384, 448)),
            6: (448, (320, 384, 448, 512, 576, 640))},
    'eac3': {1: (96, (64, 96, 128, 160, 192)),
             2: (192, (96, 128, 160, 192, 224, 256, 320, 384, 448, 512, 640)),
             6: (640, (320, 384, 448, 512, 640, 768, 1024))},
    'aac': {1: (96, (64, 96, 128)),
            2: (192, (128, 160, 192, 224, 256, 320)),
            6: (384, (256, 320, 384, 448, 512, 640))},
}
# Dolby Digital Plus below these rates has no advantage over Dolby Digital with this encoder (marked, not hidden).
EAC3_BELOW = {2: 128, 6: 384}
# The Dolby downmix level tables: index is the code in the stream, value is the number FFmpeg takes.
MIX_LEVELS = ('1.414213', '1.189207', '1.000000', '0.840896', '0.707106', '0.594603', '0.500000', '0.000000')
# The basic AC-3 centre and surround mix levels (code 3 is reserved and reads as the usual middle value).
CENTRE_LEVELS = ('0.707106', '0.594603', '0.500000', '0.594603')
SURROUND_LEVELS = ('0.707106', '0.500000', '0.000000', '0.500000')
# bsmod (service type) to FFmpeg's -audio_service_type number; 7 is voice over in mono and karaoke otherwise.
SERVICE = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6}
# Words for the settings a Run Log or a failed check names.
WORDS = {'dialnorm': 'dialogue level', 'dsur_mode': 'Dolby Surround', 'dheadphone_mode': 'Dolby Headphone',
         'dsurex_mode': 'Surround EX', 'dmix_mode': 'downmix preference', 'ltrt_cmixlev': 'Lt/Rt centre level',
         'ltrt_surmixlev': 'Lt/Rt surround level', 'loro_cmixlev': 'Lo/Ro centre level',
         'loro_surmixlev': 'Lo/Ro surround level', 'center_mixlev': 'centre mix level',
         'surround_mixlev': 'surround mix level', 'mixing_level': 'mixing level', 'room_type': 'room type',
         'copyright': 'copyright flag', 'original': 'original flag', 'ad_conv_type': 'converter type',
         'audio_service_type': 'service type'}


class ReencodeFailed(Exception):
    """A written re-encoded track failed its check. `index` is the source stream; the caller keeps that track."""

    def __init__(self, index, reason):
        super().__init__(reason)
        self.index, self.reason = index, reason


class _Bits:
    """A most-significant-bit-first reader; raises ValueError when the data ends."""

    def __init__(self, data):
        self.value, self.length, self.at = int.from_bytes(data, 'big'), len(data) * 8, 0

    def take(self, count):
        if self.at + count > self.length:
            raise ValueError('frame too short')
        self.at += count
        return (self.value >> (self.length - self.at)) & ((1 << count) - 1)


def _ac3(bits, found):
    """The rest of an AC-3 header, after the sync word. Fills `found`."""
    bits.take(16)                                   # crc1
    fscod, frmsizecod = bits.take(2), bits.take(6)
    bsid, bsmod, acmod = bits.take(5), bits.take(3), bits.take(3)
    if fscod == 3 or frmsizecod > 37 or bsid > 8:
        raise ValueError('not an AC-3 frame')
    rate = (48000, 44100, 32000)[fscod]
    found.update(acmod=acmod, sample_rate=rate, bit_rate=AC3_RATES[frmsizecod >> 1] * 1000, samples=1536)
    if bsmod:
        service = SERVICE.get(bsmod) if bsmod < 7 else (7 if acmod == 1 else 8)
        if service:
            found['audio_service_type'] = service
    if acmod & 1 and acmod != 1:
        found['center_mixlev'] = CENTRE_LEVELS[bits.take(2)]
    if acmod & 4:
        found['surround_mixlev'] = SURROUND_LEVELS[bits.take(2)]
    if acmod == 2:
        found['dsur_mode'] = bits.take(2)
    found['lfe'] = bits.take(1)
    found['dialnorm'] = -(bits.take(5) or 31)
    if bits.take(1):
        bits.take(8)
    if bits.take(1):
        bits.take(8)
        found['language_code'] = True
    if bits.take(1):
        found['mixing_level'] = 80 + bits.take(5)
        found['room_type'] = bits.take(2)
    if acmod == 0:                                  # the second channel of dual mono
        bits.take(5)
        for width in (8, 8, 7):
            if bits.take(1):
                bits.take(width)
    found['copyright'], found['original'] = bits.take(1), bits.take(1)
    if bsid == 6:                                   # alternate bit stream syntax (Annex D)
        if bits.take(1):
            found['dmix_mode'] = bits.take(2)
            for name in ('ltrt_cmixlev', 'ltrt_surmixlev', 'loro_cmixlev', 'loro_surmixlev'):
                found[name] = MIX_LEVELS[bits.take(3)]
        if bits.take(1):
            found['dsurex_mode'], found['dheadphone_mode'] = bits.take(2), bits.take(2)
            found['ad_conv_type'] = bits.take(1)
    else:
        for _ in range(2):                          # the two time codes
            if bits.take(1):
                bits.take(14)
                found['time_code'] = True


def _eac3(bits, found):
    """The rest of a Dolby Digital Plus header, after the sync word, including its mixing and information blocks."""
    strmtyp, _, frmsiz = bits.take(2), bits.take(3), bits.take(11)
    fscod = bits.take(2)
    if fscod == 3:
        fscod2, numblkscod, blocks = bits.take(2), 3, 6
        if fscod2 == 3:
            raise ValueError('not an E-AC-3 frame')
        rate = (24000, 22050, 16000)[fscod2]
    else:
        numblkscod = bits.take(2)
        blocks = (1, 2, 3, 6)[numblkscod]
        rate = (48000, 44100, 32000)[fscod]
    acmod, lfe, bsid = bits.take(3), bits.take(1), bits.take(5)
    if not 11 <= bsid <= 16:
        raise ValueError('not an E-AC-3 frame')
    found.update(acmod=acmod, lfe=lfe, sample_rate=rate, samples=256 * blocks, strmtyp=strmtyp,
                 bit_rate=(frmsiz + 1) * 16 * rate // (256 * blocks))
    found['dialnorm'] = -(bits.take(5) or 31)
    if bits.take(1):
        bits.take(8)
    if acmod == 0:
        bits.take(5)
        if bits.take(1):
            bits.take(8)
    if strmtyp == 1 and bits.take(1):
        bits.take(16)
    if bits.take(1):                                # mixing information
        if acmod > 2:
            found['dmix_mode'] = bits.take(2)
        if acmod & 1 and acmod > 2:
            found['ltrt_cmixlev'], found['loro_cmixlev'] = MIX_LEVELS[bits.take(3)], MIX_LEVELS[bits.take(3)]
        if acmod & 4:
            found['ltrt_surmixlev'], found['loro_surmixlev'] = MIX_LEVELS[bits.take(3)], MIX_LEVELS[bits.take(3)]
        if lfe and bits.take(1):
            bits.take(5)
        if strmtyp == 0:
            for _ in range(2 if acmod == 0 else 1):
                if bits.take(1):
                    bits.take(6)
            if bits.take(1):
                bits.take(6)
            mixdef = bits.take(2)
            if mixdef == 1:
                bits.take(5)
            elif mixdef == 2:
                bits.take(12)
            elif mixdef == 3:
                bits.take(8 * (bits.take(5) + 2))
            if acmod < 2:
                for _ in range(2 if acmod == 0 else 1):
                    if bits.take(1):
                        bits.take(14)
            if bits.take(1):
                if numblkscod == 0:
                    bits.take(5)
                else:
                    for _ in range(blocks):
                        if bits.take(1):
                            bits.take(5)
    if bits.take(1):                                # information block
        bsmod = bits.take(3)
        if bsmod:
            service = SERVICE.get(bsmod) if bsmod < 7 else (7 if acmod == 1 else 8)
            if service:
                found['audio_service_type'] = service
        found['copyright'], found['original'] = bits.take(1), bits.take(1)
        if acmod == 2:
            found['dsur_mode'], found['dheadphone_mode'] = bits.take(2), bits.take(2)
        if acmod >= 6:
            found['dsurex_mode'] = bits.take(2)
        if bits.take(1):
            found['mixing_level'] = 80 + bits.take(5)
            found['room_type'] = bits.take(2)
            found['ad_conv_type'] = bits.take(1)


def _dts(frame):
    """Settings of one plain DTS core frame (ETSI TS 102 114 V1.6.1, 5.4), in the same terms as the Dolby readers.
    The dialogue level is the Dolby figure that turns playback down by as much as DTS's own normalisation gain does."""
    bits = _Bits(frame[:20])
    bits.take(32 + 1 + 5)
    crc, blocks, size, amode, sfreq = bits.take(1), bits.take(7) + 1, bits.take(14) + 1, bits.take(6), bits.take(4)
    rate = {3: 32000, 8: 44100, 13: 48000}.get(sfreq)
    if not rate or amode > 9:
        raise ValueError('not a plain DTS frame')
    bits.take(5 + 1 + 1 + 1 + 1 + 1 + 3)            # rate, fixed bit, DYNF, TIMEF, AUXF, HDCD, extension kind
    extension = bits.take(1)
    bits.take(1)
    lfe = bits.take(2)
    bits.take(1 + (16 if crc else 0) + 1)
    version = bits.take(4)
    bits.take(2)
    es = bits.take(3) & 1
    bits.take(2)
    level = bits.take(4)
    gain = 16 + level if version == 6 else level if version == 7 else 0
    return {
        # The Dolby channel code that behaves the same here: mono, dual mono, stereo, or with surrounds.
        'acmod': {0: 1, 1: 0, 2: 2, 3: 2, 4: 2}.get(amode, 7), 'lfe': int(bool(lfe)), 'sample_rate': rate,
        'bit_rate': size * 8 * rate // (blocks * 32), 'dialnorm': -max(1, 31 - gain),
        'es_matrix': bool(es), 'lt_rt': amode == 4,
        # Any core extension (96/24, discrete 6.1) or a DTS-HD substream means this is not plain DTS.
        'dependent': bool(extension) or len(frame) > size}


def read_frame(frame, codec):
    """Every setting one Dolby frame states, or None when it cannot be read. `dependent` is True when the packet also
    holds a further substream (as 7.1 Dolby Digital Plus does)."""
    if codec == 'dts':
        try:
            return _dts(frame) if frame[:4] == b'\x7f\xfe\x80\x01' else None
        except ValueError:
            return None
    if codec not in SOURCE_NAMES or frame[:2] != b'\x0b\x77':
        return None
    found = {}
    try:
        bits = _Bits(frame[:96])
        bits.take(16)
        (_ac3 if codec == 'ac3' else _eac3)(bits, found)
    except ValueError:
        return None
    if codec == 'eac3':
        # A second syncframe in the same packet that is not an independent one (or is another programme).
        size = ((int.from_bytes(frame[2:4], 'big') & 0x7ff) + 1) * 2
        found['dependent'] = found.get('strmtyp') == 1 or frame[size:size + 2] == b'\x0b\x77'
    return found


# A track name that says the old format ("Dolby Digital 5.1", "DTS 1509 kbps"), and a bit rate.
OLD_FORMAT = re.compile(r'(?<![A-Za-z0-9])(?:dolby[\s_-]*digital(?:[\s_-]*plus|\+)?|dolby[\s_-]*ac[\s_-]*3'
                        r'|e[\s_-]?ac[\s_-]?3|ac[\s_-]?3|dd\+|ddp|dd'
                        r'|dts(?:[\s_-]*(?:es|hd(?:[\s_-]*(?:ma|master audio|hra))?))?)(?![A-Za-z])', re.I)
OLD_RATE = re.compile(r'[\s,@\u00b7-]*[(\[]?(?<![A-Za-z0-9.])(?:\d+(?:\.\d+)?\s*(?:kbps|kbit/s|kbits/s|kb/s)'
                      r'|\d{3,4}k(?![A-Za-z0-9]))[)\]]?', re.I)
# Settings that must stay the same all through a track, because the new track states one value throughout.
STEADY = ('acmod', 'dialnorm', 'dsur_mode', 'dheadphone_mode', 'dsurex_mode', 'es_matrix', 'lt_rt')


def renamed_title(text, codec):
    """A track name after a re-encode: the old format becomes the new one and the old bit rate goes. A name that says
    neither is returned unchanged."""
    if not text or not (OLD_FORMAT.search(text) or OLD_RATE.search(text)):
        return text
    changed = OLD_FORMAT.sub(TARGET_NAMES[codec], OLD_RATE.sub('', text))
    changed = re.sub(r'\(\s*\)|\[\s*\]', '', changed)
    return re.sub(r'\s{2,}', ' ', changed).strip(' ,-\u00b7@') or TARGET_NAMES[codec]


def unsteady(frames, codec):
    """Why a whole track (all its packets) must be kept as it is, or None when it may be re-encoded."""
    read = [read_frame(frame, codec) for frame in frames]
    if codec == 'dts' and (not read or any(not found or found['dependent'] for found in read)):
        return 'part of it is not plain DTS'
    if not read or any(found is None for found in read):
        return 'part of it could not be read'
    if any(found.get('dependent') for found in read):
        return 'part of it has extra channels in a second stream'
    changed = [name for name in STEADY if len({str(found.get(name)) for found in read}) > 1]
    if changed:
        words = dict(WORDS, acmod='speaker arrangement', es_matrix='DTS-ES matrix mark', lt_rt='Lt/Rt matrix mark')
        return (f'its {", ".join(words[name] for name in changed)} changes partway through, and a re-encoded track '
                'can state only one')
    return None


def packets(ffmpeg, ffprobe, path, index, codec, count=None):
    """The sound packets of one Dolby stream, copied out as they are (nothing is decoded). `count` limits them."""
    sizes = subprocess.run([ffprobe, '-v', 'error', '-select_streams', str(index),
                            *(('-read_intervals', f'%+#{count}') if count else ()), '-show_entries', 'packet=size',
                            '-of', 'csv=p=0', str(path)], check=True, capture_output=True).stdout.split()
    data = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                           *(('-frames:a', str(count)) if count else ()), '-f', codec, '-'], check=True,
                          capture_output=True).stdout
    found, at = [], 0
    for value in sizes[:count]:
        size = int(value.strip(b','))
        found.append(data[at:at + size])
        at += size
    return found


def first_settings(ffmpeg, ffprobe, path, index, codec):
    """The settings of the first frame, or None when they cannot be read."""
    try:
        found = packets(ffmpeg, ffprobe, path, index, codec, count=1)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None
    return read_frame(found[0], codec) if found else None


def bucket(channels):
    """The table row for a channel count, or None (over six channels, or none)."""
    return channels if channels in (1, 2) else 6 if 3 <= channels <= 6 else None


def source_rate(stream, settings):
    """The source's own bit rate in kb/s (the probe's, else the frame's), or 0."""
    try:
        rate = int(stream.get('bit_rate') or 0)
    except ValueError:
        rate = 0
    return round((rate or (settings or {}).get('bit_rate') or 0) / 1000)


def ineligible(stream, settings, spatial=False, plain_dts=True):
    """Why this track is never offered, or None when it may be. `spatial` is the worker's own finding (Atmos, DTS:X,
    Auro-3D, IAMF or another spatial format); `plain_dts` is False for any DTS that is not plain core DTS."""
    if stream.get('codec_type') != 'audio' or stream.get('codec_name') not in SOURCE_NAMES:
        return 'Only Dolby Digital, Dolby Digital Plus and plain DTS tracks can be re-encoded.'
    if stream.get('codec_name') == 'dts' and not plain_dts:
        return 'Only plain DTS can be re-encoded; this is another kind of DTS, or its kind is not known.'
    if spatial or 'atmos' in str(stream.get('profile') or '').lower():
        return 'Spatial sound (such as Dolby Atmos) would be lost.'
    if bucket(stream.get('channels') or 0) is None:
        return 'Tracks with more than six channels would lose channels.'
    if int(stream.get('sample_rate') or 0) not in SAMPLE_RATES:
        return 'The sample rate is not one the encoders take.'
    if not stream.get('channel_layout') or stream.get('channel_layout') == 'unknown':
        return 'The speaker layout is not known.'
    if settings is None:
        return 'The track could not be read, so it is left alone.'
    if settings.get('dependent'):
        return 'The track has extra channels or an extension, which would be lost.'
    if settings.get('acmod') == 0:
        return 'Two separate mono programmes (dual mono) would be merged.'
    if not source_rate(stream, settings):
        return 'The source bit rate is not known.'
    return None


def oversized(stream, rate):
    """Whether the track may use more data than it needs. Only a hint; nothing is ever changed because of it."""
    channels = stream.get('channels') or 0
    if channels == 1:
        return rate > 192
    if channels == 2:
        return rate > 320
    if 3 <= channels <= 5:
        return rate > 448
    if channels == 6 and stream.get('codec_name') == 'dts':
        return rate > 640
    # 5.1: 640 is the usual Blu-ray Dolby Digital rate, so only an unusually large Dolby Digital Plus track is flagged.
    return channels == 6 and stream.get('codec_name') == 'eac3' and rate > 1024


def usual_words(channels):
    """The rate that is usual for a channel count, for the hint."""
    return {1: '96 to 192 kb/s', 2: '192 to 256 kb/s'}.get(channels, '384 to 640 kb/s')


def rate_choices(codec, channels, rate):
    """(default, choices) in kb/s for a target, only rates below the source's own `rate`; (None, []) when none."""
    row = bucket(channels)
    if row is None or codec not in TABLE:
        return None, []
    default, values = TABLE[codec][row]
    allowed = [value for value in values if value < rate and (codec != 'ac3' or value in AC3_RATES)]
    if not allowed:
        return None, []
    return (default if default in allowed else allowed[-1]), allowed


def flagged_matrix(settings):
    """Whether the track says it is Dolby Surround, Headphone or Surround EX / Pro Logic IIz."""
    return (bool(settings.get('es_matrix') or settings.get('lt_rt')) or settings.get('dsur_mode') == 2 or settings.get('dheadphone_mode') == 2
            or settings.get('dsurex_mode') in (2, 3))


def not_recommended(codec, channels, rate, settings):
    """Why a choice is not recommended (it is still allowed), or None."""
    if codec == 'aac':
        if flagged_matrix(settings):
            return 'Not recommended: AAC cannot say that this sound is surround or headphone encoded.'
        if settings.get('dialnorm', -31) != -31:
            return 'Not recommended: AAC cannot carry the dialogue level.'
    if codec == 'eac3' and rate < EAC3_BELOW.get(bucket(channels), 0):
        return 'Not recommended below this rate: no better than Dolby Digital and less widely played.'
    return None


def carried(settings, codec):
    """The FFmpeg Dolby encoder options that keep the source's settings, as {name: value}. {} for AAC."""
    if codec not in ('ac3', 'eac3'):
        return {}
    acmod = settings.get('acmod', 0)
    centre, surround, stereo = bool(acmod & 1 and acmod != 1), bool(acmod & 4), acmod == 2
    wanted = {name: settings[name] for name in
              ('dialnorm', 'copyright', 'original', 'mixing_level', 'room_type', 'audio_service_type', 'ad_conv_type')
              if name in settings}
    if 'mixing_level' not in wanted:
        wanted.pop('ad_conv_type', None)
        wanted.pop('room_type', None)
    if stereo:
        wanted.update({name: settings[name] for name in ('dsur_mode', 'dheadphone_mode') if name in settings})
    if acmod >= 6 and 'dsurex_mode' in settings:
        wanted['dsurex_mode'] = settings['dsurex_mode']
    if 'dmix_mode' in settings and acmod > 2:
        wanted['dmix_mode'] = settings['dmix_mode']
    # The two kinds of downmix level. A plain AC-3 source only states the basic pair; it stands in for Lo/Ro.
    for present, suffix, basic in ((centre, 'cmixlev', 'center_mixlev'), (surround, 'surmixlev', 'surround_mixlev')):
        if not present:
            continue
        for kind in ('ltrt', 'loro'):
            if f'{kind}_{suffix}' in settings:
                wanted[f'{kind}_{suffix}'] = settings[f'{kind}_{suffix}']
        if codec == 'ac3':
            value = settings.get(basic) or settings.get(f'loro_{suffix}')
            # The basic AC-3 field holds fewer levels than the extended ones.
            if value in (CENTRE_LEVELS if basic == 'center_mixlev' else SURROUND_LEVELS):
                wanted[basic] = value
        elif f'loro_{suffix}' not in settings and basic in settings:
            wanted[f'loro_{suffix}'] = settings[basic]
    return wanted


def option_arguments(position, codec, rate, wanted):
    """The FFmpeg output options for one Dolby target (AAC has its own, in the worker)."""
    options = [f'-c:{position}', codec, f'-b:{position}', f'{rate}k']
    for name, value in wanted.items():
        options.extend((f'-{name}:{position}', str(value)))
    return options


def refused_settings(ffmpeg, codec, rate, layout, sample_rate, wanted):
    """The setting names the encoder will not take for this layout, found with a tenth of a second of silence.
    Only the service type has restrictions, so only it is retried without. Returns None when the encoder fails anyway."""
    def works(settings):
        return subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                               f'anullsrc=r={sample_rate}:cl={layout}', '-t', '0.1',
                               *option_arguments(0, codec, rate, settings), '-f', 'null', '-'],
                              capture_output=True).returncode == 0
    if works(wanted):
        return []
    if 'audio_service_type' in wanted and works({k: v for k, v in wanted.items() if k != 'audio_service_type'}):
        return ['audio_service_type']
    return None


def losses(settings, codec, refused=()):
    """What a re-encode of this source to `codec` cannot carry, as [{heading, effect}] for the person to read."""
    def item(heading, effect):
        return {'heading': heading, 'effect': effect}
    found = [item('Re-encoded', 'Some sound quality is lost for good in the new file. The original file is not changed.'),
             item('Dynamic range compression values', 'Night mode on a receiver or television will have no effect.')]
    if settings.get('language_code'):
        found.append(item('Language code inside the sound', 'The track keeps its ordinary language tag.'))
    if settings.get('time_code'):
        found.append(item('Time code inside the sound', 'Players do not use it.'))
    dts = 'es_matrix' in settings
    if settings.get('es_matrix'):
        found.append(item('DTS-ES matrix mark', 'A receiver will not bring out the extra back centre channel by '
                                                'itself.'))
    if settings.get('lt_rt'):
        found.append(item('Lt/Rt matrix mark', 'Players will not switch surround decoding on by themselves.'))
    if dts:
        found.append(item('Other DTS details', 'Downmix and other details inside the sound are not kept; players use '
                                               'their own way of folding the sound down.'))
    if codec == 'aac':
        level = settings.get('dialnorm', -31)
        if level != -31:
            found.append(item('Dialogue level', f'The track may play {31 + level} dB louder than the original on '
                                                'equipment that applies the level.'))
        for name, value, heading in (('dsur_mode', (2,), 'Dolby Surround flag'),
                                     ('dheadphone_mode', (2,), 'Dolby Headphone flag'),
                                     ('dsurex_mode', (2, 3), 'Surround EX flag')):
            if settings.get(name) in value:
                found.append(item(heading, 'Players will not switch the mode on automatically.'))
        if any(name in settings for name in ('dmix_mode', 'loro_cmixlev', 'loro_surmixlev', 'ltrt_cmixlev',
                                             'center_mixlev', 'surround_mixlev')):
            found.append(item('Downmix preference', 'Players use their own way of folding the sound down to stereo.'))
        if 'audio_service_type' in settings:
            found.append(item('Service type', 'The mark for commentary, description and the like inside the sound is '
                                              'not kept. The track keeps its title and flags.'))
        if not dts:
            found.append(item('Other Dolby details',
                              'Mixing level, room type and copyright marks inside the sound are not kept.'))
    elif 'audio_service_type' in refused:
        found.append(item('Service type', 'The new format cannot hold it for these speakers.'))
    return found


def channel_words(layout, channels):
    """A short speaker description: mono, 2.0, 5.1 and so on."""
    return {'mono': 'mono', 'stereo': '2.0', '5.1': '5.1', '5.1(side)': '5.1'}.get(layout, layout or f'{channels} channels')


def kept_words(wanted):
    """The kept settings in plain words, for the Run Log."""
    parts = []
    for name, value in wanted.items():
        if name == 'dialnorm':
            parts.append(f'dialogue level {value} dB')
        elif name in ('dsur_mode', 'dheadphone_mode', 'dsurex_mode'):
            if value == 2 or name == 'dsurex_mode' and value == 3:
                parts.append(WORDS[name] if value == 2 else 'Pro Logic IIz')
        elif name == 'dmix_mode' and value:
            parts.append(WORDS[name])
        elif name.endswith('mixlev') and 'downmix levels' not in parts:
            parts.append('downmix levels')
    return ', '.join(parts)


def end_time(ffprobe, path, index):
    """When the last packet of a stream stops, in seconds (None when no packet states a time)."""
    text = subprocess.run([ffprobe, '-v', 'error', '-select_streams', str(index), '-show_entries',
                           'packet=pts_time,duration_time', '-of', 'csv=p=0', str(path)], check=True,
                          capture_output=True, text=True).stdout
    ends = []
    for line in text.splitlines():
        fields = line.split(',')
        try:
            ends.append(float(fields[0]) + float(fields[1]))
        except (ValueError, IndexError):
            continue
    return max(ends) if ends else None


def check(ffmpeg, ffprobe, source, original, output, written, target):
    """Problems with one written re-encoded track ([] when it passes), and its size in bytes.
    `target` holds codec, bit_rate (kb/s), layout, channels, rate (the sample rate) and wanted (the settings that
    had to be kept)."""
    codec, problems = target['codec'], []
    for field, words in (('codec_name', 'format'), ('channels', 'channel count'), ('channel_layout', 'speaker layout'),
                         ('sample_rate', 'sample rate')):
        expected = codec if field == 'codec_name' else target[{'channel_layout': 'layout',
                                                               'sample_rate': 'rate'}.get(field, field)]
        if str(written.get(field)) != str(expected):
            problems.append(f'the {words} is {written.get(field)}, not {expected}')
    sizes = [int(v.strip(',')) for v in subprocess.run(
        [ffprobe, '-v', 'error', '-select_streams', str(written['index']), '-show_entries', 'packet=size', '-of',
         'csv=p=0', str(output)], check=True, capture_output=True, text=True).stdout.split()]
    if not sizes:
        return problems + ['the new track holds no sound'], 0
    before, after = end_time(ffprobe, source, original['index']), end_time(ffprobe, output, written['index'])
    # One frame of the new codec, plus the 1 ms steps MKV rounds times to.
    allowed = (1024 if codec == 'aac' else 1536) / int(target['rate']) + 0.002
    if before is None or after is None or abs(after - before) > allowed:
        problems.append('the length differs from the source by more than one frame')
    if codec == 'aac':
        # Variable rate with a target: it may come in well under, but must not come out far over.
        if before and sum(sizes) * 8 / before / 1000 > max(target['bit_rate'] * 1.3, target['bit_rate'] + 48):
            problems.append('the bit rate is far above the chosen one')
        if written.get('profile') != 'LC':
            problems.append('it is not AAC-LC')
        return problems, sum(sizes)
    frames = packets(ffmpeg, ffprobe, output, written['index'], codec)
    read = [read_frame(frame, codec) for frame in frames]
    if not read or any(frame is None for frame in read):
        return problems + ['its settings could not be read back'], sum(sizes)
    # 44.1 kHz frames alternate between two sizes, so the stated rate is compared with 1% room.
    if any(abs(frame['bit_rate'] - target['bit_rate'] * 1000) > target['bit_rate'] * 10 for frame in read):
        problems.append(f'the bit rate is not {target["bit_rate"]} kb/s')
    for name, value in target['wanted'].items():
        wrong = [frame for frame in read if str(frame.get(name)) != str(value)]
        if wrong:
            problems.append(f'the {WORDS.get(name, name)} was not kept')
    return problems, sum(sizes)


# ---------------------------------------------------------------------------------------------------------------------
# What each join target can carry, and the gate that uses it (#661, D-485 to D-488; plan docs/plans/join-audio-match.md,
# stage 1). Nothing here converts anything: it only answers "may this track be turned into that format, and what is lost?".
# Kept in this one file so it can move to MeedyaSuite-core unchanged (D-307).
# ---------------------------------------------------------------------------------------------------------------------

# The features of a track that a conversion must keep (D-486), each in plain words. Order is the order reasons are given in.
UNIQUE_FEATURES = ('dialnorm', 'surround_mark', 'headphone_mark', 'surround_ex', 'downmix', 'details')
# In the 'carries' tables below: True = the target keeps it; False = it cannot; 'default' = only the ordinary value
# (dialogue level -31 dB) is possible, because the encoder cannot write another.
# Speaker arrangements (FFmpeg names, as ffprobe reports them) each lossy encoder takes, measured on FFmpeg 9.1.
_DOLBY_LAYOUTS = frozenset(('mono', 'stereo', '3.0(back)', '3.0', 'quad(side)', 'quad', '4.0', '5.0(side)', '5.0', '2.1',
                            '3.1', '4.1', '5.1(side)', '5.1'))
# FFmpeg's DTS core encoder ('dca') takes only these (measured), at most 48 kHz.
_DTS_LAYOUTS = frozenset(('mono', 'stereo', 'quad(side)', '5.0(side)', '5.1(side)'))
# FFmpeg's native AAC encoder ('aac') writes these arrangements under exactly the name given (measured on FFmpeg 9.1, 21 December
# 2026: any other name is silently relabelled or mixed into one of these, for example 5.1(side) is written as 5.1). Sample rates
# 7350 Hz to 96000 Hz.
_AAC_LAYOUTS = frozenset(('mono', 'stereo', '2.1', '3.0', '3.0(back)', '4.0', 'quad', '3.1', '4.1', '5.0', '5.1', '7.0', '7.1',
                          '7.1(wide)'))
_AAC_RATES = (7350, 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000)
# FFmpeg's ALAC encoder ('alac') takes only these (its own list; anything else is mixed into one of them). Any sample rate.
_ALAC_LAYOUTS = frozenset(('mono', 'stereo', '3.0', '4.0', '5.0', '5.1', '6.1(back)', '7.1(wide)'))
# The one table: target code -> name, lossy or not, speaker arrangements (None = any up to `max_channels`), sample rates,
# and what it carries. Dolby targets copy every Dolby setting (see `carried`) FROM THE FILE BEING MATCHED, so for them True
# means "can be written"; whether the source's own value survives is decided by `dolby_copy_differences`. The DTS core encoder writes a fixed header
# (no dialogue level other than the ordinary one, no marks, no downmix, no extras), so it carries nothing else; stage 3
# may raise 'dialnorm' to True once the header write and read-back exist. Uncompressed targets keep the sound exactly and
# no setting at all.
JOIN_TARGET_CARRIES = {
    'ac3': {'name': 'Dolby Digital', 'lossy': True, 'layouts': _DOLBY_LAYOUTS, 'max_channels': 6,
            'rates': (32000, 44100, 48000),
            'carries': {name: True for name in UNIQUE_FEATURES}},
    'eac3': {'name': 'Dolby Digital Plus', 'lossy': True, 'layouts': _DOLBY_LAYOUTS, 'max_channels': 6,
             'rates': (32000, 44100, 48000),
             'carries': {name: True for name in UNIQUE_FEATURES}},
    'dts': {'name': 'DTS', 'lossy': True, 'layouts': _DTS_LAYOUTS, 'max_channels': 6,
            'rates': (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000),
            'carries': {'dialnorm': 'default', 'surround_mark': False, 'headphone_mark': False, 'surround_ex': False,
                        'downmix': False, 'details': False}},
    # AAC and ALAC (Apple's lossless format) carry none of the Dolby or DTS labels: no dialogue level, marks, downmix levels or
    # night-mode values (measured: neither encoder has an option for any of them), so a labelled source gives a refusal for AAC
    # (lossy: the labels would be lost without the person being able to keep the sound exact) and a listed loss for ALAC (lossless,
    # D-489), as for FLAC.
    'aac': {'name': 'AAC', 'lossy': True, 'layouts': _AAC_LAYOUTS, 'max_channels': 8, 'rates': _AAC_RATES,
            'carries': {'dialnorm': 'default', 'surround_mark': False, 'headphone_mark': False, 'surround_ex': False,
                        'downmix': False, 'details': False}},
    'alac': {'name': 'ALAC', 'lossy': False, 'layouts': _ALAC_LAYOUTS, 'max_channels': 8, 'rates': None,
             'carries': {'dialnorm': 'default', 'surround_mark': False, 'headphone_mark': False, 'surround_ex': False,
                         'downmix': False, 'details': False}},
    'flac': {'name': 'FLAC', 'lossy': False, 'layouts': None, 'max_channels': 8, 'rates': None,
             'carries': {'dialnorm': 'default', 'surround_mark': False, 'headphone_mark': False, 'surround_ex': False,
                         'downmix': False, 'details': False}},
    'pcm_s16le': {'name': 'PCM 16-bit', 'lossy': False, 'layouts': None, 'max_channels': 8, 'rates': None,
                  'carries': {'dialnorm': 'default', 'surround_mark': False, 'headphone_mark': False,
                              'surround_ex': False, 'downmix': False, 'details': False}},
    'pcm_s24le': {'name': 'PCM 24-bit', 'lossy': False, 'layouts': None, 'max_channels': 8, 'rates': None,
                  'carries': {'dialnorm': 'default', 'surround_mark': False, 'headphone_mark': False,
                              'surround_ex': False, 'downmix': False, 'details': False}},
}
# Words in a probed profile or codec name that mean spatial or object sound (Atmos, DTS:X, DTS-UHD, IAMF, Auro-3D).
_SPATIAL_WORDS = ('atmos', 'dts:x', 'dts-uhd', 'iamf', 'auro')
# The ordinary downmix level (-3 dB), which is what a Dolby stream says when nobody chose anything else.
_ORDINARY_MIX = '0.707106'
# The two downmix levels FFmpeg's and HandBrake's Dolby encoders write into every 5.1 file by default (centre -4.5 dB,
# surround -6 dB). They are the encoder's defaults, not something anyone chose, so conversions that lose them are an agreed
# loss, not a refusal (D-491). Any other pair of levels is deliberate and still refuses (D-486).
_DEFAULT_CENTRE_MIX, _DEFAULT_SURROUND_MIX = '0.594603', '0.500000'
DEFAULT_DOWNMIX_TEXT = 'downmix levels (centre -4.5 dB, surround -6 dB)'
_CENTRE_MIX_NAMES = ('center_mixlev', 'ltrt_cmixlev', 'loro_cmixlev')
_SURROUND_MIX_NAMES = ('surround_mixlev', 'ltrt_surmixlev', 'loro_surmixlev')
# Source codecs whose sound is already uncompressed or lossless, so converting them adds no second round of compression.
_LOSSLESS_SOURCES = ('flac', 'alac', 'truehd', 'mlp', 'wavpack', 'tta', 'ape')


def spatial_sound(track):
    """The name of the spatial or object sound a probed track has (Atmos, DTS:X and so on), or '' when it has none."""
    text = f"{track.get('profile', '')} {track.get('codec_name', '')}".lower()
    return next((word for word in _SPATIAL_WORDS if word in text), '')


def is_default_downmix(settings):
    """True when the downmix levels a track states are exactly the encoder default pair (centre -4.5 dB, surround -6 dB, in
    every place they are stated) and no downmix preference is stated (D-491). Anything else is a deliberate choice."""
    centre = [str(settings[name]) for name in _CENTRE_MIX_NAMES if name in settings]
    surround = [str(settings[name]) for name in _SURROUND_MIX_NAMES if name in settings]
    return (bool(centre) and bool(surround) and not settings.get('dmix_mode')
            and all(value == _DEFAULT_CENTRE_MIX for value in centre)
            and all(value == _DEFAULT_SURROUND_MIX for value in surround))


def unique_features(settings):
    """The unique features a track's frame settings (from `read_frame`) state, as {feature: plain description}.
    Only values a plain encoder would not write by itself count: dialogue level other than -31 dB, a surround, headphone or
    EX mark, downmix levels other than -3 dB or a stated downmix preference, and the service type, mixing level, room type
    and copyright mark. Night-mode values are not listed here: they are the agreed loss (D-486)."""
    found = {}
    level = settings.get('dialnorm', -31)
    if level != -31:
        found['dialnorm'] = f'dialogue level ({level} dB)'
    if settings.get('dsur_mode') == 2 or settings.get('lt_rt'):
        found['surround_mark'] = 'Dolby Surround (matrix-encoded stereo) mark'
    if settings.get('dheadphone_mode') == 2:
        found['headphone_mark'] = 'Dolby Headphone mark'
    if settings.get('dsurex_mode') in (2, 3) or settings.get('es_matrix'):
        found['surround_ex'] = 'Surround EX / DTS-ES back-centre mark'
    levels = [settings[name] for name in ('center_mixlev', 'surround_mixlev', 'ltrt_cmixlev', 'ltrt_surmixlev',
                                         'loro_cmixlev', 'loro_surmixlev') if name in settings]
    if settings.get('dmix_mode') or any(value != _ORDINARY_MIX for value in levels):
        found['downmix'] = DEFAULT_DOWNMIX_TEXT if is_default_downmix(settings) else 'downmix levels'
    if any(settings.get(name) for name in ('audio_service_type', 'mixing_level', 'room_type', 'copyright')):
        found['details'] = 'service type, mixing level, room type or copyright mark'
    return found


# The frame-setting names behind each unique feature, so the setting a source states can be compared with the one a Dolby
# target will write (the file being matched supplies the target's settings, not the clip being converted).
FEATURE_KEYS = {'dialnorm': ('dialnorm',), 'surround_mark': ('dsur_mode', 'lt_rt'), 'headphone_mark': ('dheadphone_mode',),
                'surround_ex': ('dsurex_mode', 'es_matrix'),
                'downmix': ('center_mixlev', 'surround_mixlev', 'ltrt_cmixlev', 'ltrt_surmixlev', 'loro_cmixlev',
                            'loro_surmixlev', 'dmix_mode'),
                'details': ('audio_service_type', 'mixing_level', 'room_type', 'copyright')}


def dolby_copy_differences(source_settings, reference_settings, codec):
    """The unique features (keys of UNIQUE_FEATURES) on which the converted track would NOT match the clip, because a join
    copies the settings of the file being matched, not of the clip being converted (#661, D-486). Compared both ways: a
    feature the clip states that the written settings lack or change, and a feature the written settings state that the
    clip does not (its unstated value is the ordinary one: dialogue level -31 dB, -3 dB downmix levels, no marks), so
    nothing changes silently. A clip with no readable settings (PCM, AAC, FLAC) has the ordinary values."""
    # What the encoder will really be given: the reference's settings, cut down to what it can take.
    kept = carried(reference_settings, codec) if reference_settings else {}
    stated, written = unique_features(source_settings), unique_features(kept)
    differing = []
    for feature in UNIQUE_FEATURES:
        if feature not in stated and feature not in written:
            continue
        # Stated by one side only, or stated by both with another value for a setting both name.
        if feature not in stated or feature not in written or any(
                name in source_settings and name in kept and str(source_settings[name]) != str(kept[name])
                for name in FEATURE_KEYS[feature]):
            differing.append(feature)
    return differing


def downmix_difference_is_default(source_settings, reference_settings, codec):
    """For a Dolby target, whether every downmix level involved in a difference is the encoder default pair (D-491): the
    clip's own levels (if it states any) and the levels the matched file will write. True means an agreed loss; False means
    a deliberately chosen level is involved and the conversion is refused."""
    kept = carried(reference_settings, codec) if reference_settings else {}
    return all(feature not in side or side['downmix'] == DEFAULT_DOWNMIX_TEXT
               for side in (unique_features(source_settings), unique_features(kept)) for feature in ('downmix',))


# The words a join uses for a stereo track whose matrix mark cannot be kept because the track is widened to more speakers (D-488).
# MATRIX_UPMIX_LABEL is the label in the "Upmix or downmix" mode (exact wording fixed by the owner). The two effect texts are for
# the loss list: the first when the surround channels are estimated, the second when the stereo just plays from the front speakers.
MATRIX_UPMIX_LABEL = 'Approximate surround upmix (not Dolby Pro Logic)'
MATRIX_LOSS_MIX = ('This stereo track says it holds surround sound folded into two channels. A track with more speakers cannot '
                   'say that. Its centre, surround and bass channels are estimated by an approximate surround upmix '
                   '(not Dolby Pro Logic).')
MATRIX_LOSS_KEEP = ('This stereo track says it holds surround sound folded into two channels. A track with more speakers cannot '
                    'say that, and nothing unfolds it: it plays from the front left and right speakers.')


def matrix_mark_loss(source_codec, speakers):
    """The loss item for the matrix mark (Dolby Surround, or DTS Lt/Rt) of a stereo track that is widened to more speakers:
    {'heading', 'effect', 'widened': True}. `source_codec` names the track's own format ('dts' gives the DTS heading); `speakers`
    is the join's speaker mode ('mix' says the surround channels are estimated; anything else says nothing unfolds the sound)."""
    return {'heading': 'DTS Lt/Rt matrix mark' if source_codec == 'dts' else 'Dolby Surround mark',
            'effect': MATRIX_LOSS_MIX if speakers in ('mix', 'mix-plain') else MATRIX_LOSS_KEEP, 'widened': True}


# The unique features that are only labels about the sound (dialogue level, and the service type, mixing level, room type and
# copyright mark): a shorter clip may lose them when the person agrees (D-515). Marks, downmix levels and spatial sound never may.
AGREEABLE_LABELS = ('dialnorm', 'details')


def label_values(settings, feature):
    """The labels of an agreeable feature (a member of AGREEABLE_LABELS) that `settings` state, as [(setting key, plain value)],
    in a fixed order, for example [('dialnorm', '-27 dB')] or [('room_type', '1 (large room)')]. Used to word the loss
    so the value is part of what the person agrees to (D-515)."""
    found = []
    if feature == 'dialnorm':
        # The dialogue level, in dB (the ordinary -31 dB is not a stated label).
        if settings.get('dialnorm', -31) != -31:
            found.append(('dialnorm', f'{settings["dialnorm"]} dB'))
    elif feature == 'details':
        # Each detail the track states, in plain words.
        if settings.get('audio_service_type'):
            found.append(('audio_service_type', str(settings['audio_service_type'])))
        if settings.get('mixing_level'):
            found.append(('mixing_level', f'{settings["mixing_level"]} dB'))
        if settings.get('room_type'):
            room = {1: 'large room', 2: 'small room'}.get(settings['room_type'])
            found.append(('room_type', str(settings['room_type']) + (f' ({room})' if room else '')))
        if settings.get('copyright'):
            found.append(('copyright', 'on'))
    return found


def join_target_gate(track, settings, target, shape=True, widened=False, speakers='keep', shorter=False):
    """May this probed audio `track` (with the frame `settings` read from it, {} when unknown) be turned into `target`
    (a key of JOIN_TARGET_CARRIES) so joined clips match? Returns {'allowed': bool, 'reasons': [plain sentences, empty
    when allowed], 'losses': [{heading, effect}] the person must agree to when allowed}. Spatial sound, a layout or rate
    the encoder cannot hold, and any unique feature a lossy target cannot carry refuse it (D-485, D-486). Labels an
    uncompressed target (PCM, FLAC) cannot carry, night-mode values and the second round of compression are listed
    losses, never refusals (D-489). Sample rate is never changed here. With `shape=False` the speaker arrangement and
    sample rate are not judged (a caller that has its own checks for them passes it). With `widened=True` (a stereo track that
    is to get more speakers) the Dolby Surround or DTS Lt/Rt mark is never a refusal, for any target that cannot carry it: it is
    a listed loss, worded for the speaker mode `speakers` (D-488). With `shorter=True` (the clip is strictly shorter than the
    one being matched) the label-only features (AGREEABLE_LABELS) a lossy target cannot carry are listed losses with their
    values, not refusals (D-515); every other feature still refuses."""
    entry = JOIN_TARGET_CARRIES.get(target)
    if entry is None:
        return {'allowed': False, 'reasons': [f'{target} is not a format a join can convert audio to.'], 'losses': []}
    name, reasons = entry['name'], []
    spatial = spatial_sound(track)
    if spatial:
        reasons.append(f'This track has spatial or object sound ({track.get("profile") or spatial}). Converting it to '
                       f'{name} would lose that, so it is left as it is.')
    layout, channels = track.get('channel_layout'), track.get('channels') or 0
    layout = layout or {1: 'mono', 2: 'stereo'}.get(channels)
    if not shape:
        pass
    elif entry['layouts'] is not None and layout not in entry['layouts']:
        reasons.append(f'{name} cannot hold the speaker arrangement of this track ({layout or f"{channels} channels"}).')
    elif channels > entry['max_channels']:
        reasons.append(f'{name} cannot hold {channels} channels.')
    rate = int(track.get('sample_rate') or 0)
    if shape and entry['rates'] is not None and rate not in entry['rates']:
        reasons.append(f'{name} cannot be made at {rate} Hz, and a join never changes the sample rate.')
    label_losses = []
    feature_headings = {'dialnorm': 'Dialogue level', 'surround_mark': 'Dolby Surround mark', 'headphone_mark': 'Headphone mark',
                        'surround_ex': 'Surround EX / DTS-ES mark', 'downmix': 'Downmix levels',
                        'details': 'Service type, mixing level, room type or copyright mark'}
    for feature, description in unique_features(settings).items():
        carries = entry['carries'][feature]
        if carries is True:
            continue
        if widened and feature == 'surround_mark':
            # A widened stereo track cannot keep the matrix mark in any target, lossy or not: an agreed loss, never a refusal (D-488).
            label_losses.append(matrix_mark_loss(track.get('codec_name'), speakers))
            continue
        if carries == 'default' and feature == 'dialnorm' and settings.get('dialnorm', -31) == -31:
            continue
        if feature == 'downmix' and description == DEFAULT_DOWNMIX_TEXT:
            # The encoder's own default pair: an agreed loss for every target that cannot hold it (D-491).
            label_losses.append({'heading': 'Downmix levels (centre -4.5 dB, surround -6 dB)',
                                 'effect': f'{name} cannot hold this track\'s {description}. They are the encoder\'s '
                                           f'default values, so they are not kept.'})
            continue
        if not entry['lossy']:
            # Uncompressed targets keep the sound exactly, so a label they cannot hold is a listed loss, never a refusal (D-489).
            label_losses.append({'heading': feature_headings[feature],
                                 'effect': f'{name} cannot hold this track\'s {description}, so it is not kept.'})
            continue
        if shorter and feature in AGREEABLE_LABELS:
            # A shorter clip may lose a label when the person agrees; each value is its own loss (D-515).
            for key, value in label_values(settings, feature):
                label_losses.append({'heading': f'{WORDS[key]} {value}', 'label': True,
                                     'key': key, 'why': f'{name} cannot hold it',
                                     'effect': f'{name} cannot hold this track\'s {WORDS[key]} ({value}), so it is not kept.'})
            continue
        reasons.append(f'{name} cannot keep this track\'s {description}, so this track is not converted to it.')
    if reasons:
        return {'allowed': False, 'reasons': reasons, 'losses': []}
    losses = list(label_losses)
    if entry['lossy'] and str(track.get('codec_name', '')) not in _LOSSLESS_SOURCES and not str(
            track.get('codec_name', '')).startswith('pcm'):
        losses.append({'heading': 'Re-encoded', 'effect': 'This is a second round of compression: some sound quality is '
                       'lost for good in the new track. The original file is not changed.'})
    if track.get('codec_name') in SOURCE_NAMES:
        losses.append({'heading': 'Dynamic range compression values',
                       'effect': 'Night mode on a receiver or television will have no effect.'})
    return {'allowed': True, 'reasons': [], 'losses': losses}
