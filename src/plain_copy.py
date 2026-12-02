# Copy other kinds of media file into MKV, MP4, MOV or WebM without re-encoding.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Which video containers can hold a file's tracks, and how a plain copy is made and checked.

MKV, MP4, M4V and MOV inputs have the full remux workflow. Every other accepted input is copied as
it is: each audio and video track must be one the output can hold, and the result is checked track
by track. Subtitles never decide which outputs are offered: they are converted where possible and
named when they are left out.
"""
from fractions import Fraction
import re

# Inputs with the full workflow.
FULL_INPUTS = {'.mkv', '.mp4', '.m4v', '.mov'}
# Further video files, then raw video streams without a container.
OTHER_VIDEO = {'.mk3d', '.webm', '.ogv', '.mpg', '.mpeg', '.vob', '.evo', '.ts', '.m2ts', '.mts', '.avi', '.wmv', '.asf',
               '.flv', '.3gp', '.3g2', '.mxf',
               # P36: more names of transport and program streams, and other containers FFmpeg reads.
               '.m2t', '.tp', '.trp', '.evob', '.mod', '.tod', '.vro', '.wtv', '.f4v', '.divx', '.dv', '.nut',
               '.ivf', '.obu', '.av1'}
# Television recordings: transport streams. Joining, Metadata and the trim player take these (P37, D-045): Joining
# copies each into a temporary MKV first.
TELEVISION = {'.ts', '.m2ts', '.mts', '.m2t', '.tp', '.trp'}
# DVD and camcorder files (program streams). Only Joining takes these, as it takes television recordings: each is
# copied into a temporary MKV first (#192, D-096).
PROGRAM_STREAMS = {'.vob', '.mpg', '.mpeg', '.evo', '.evob', '.mod', '.tod', '.vro'}
RAW_VIDEO = {'.h264', '.264', '.avc', '.h265', '.265', '.hevc', '.m2v', '.m1v'}
AUDIO_FILES = {'.m4a', '.m4b', '.qta', '.mka', '.weba', '.mp3', '.mp2', '.mpa', '.aac', '.ac3', '.eac3', '.ec3',
               '.ac4', '.dts', '.dtshd', '.thd', '.truehd', '.mlp', '.flac', '.wav', '.aif', '.aiff', '.caf',
               '.wma', '.ogg', '.oga', '.opus', '.vorbis', '.tta', '.w64', '.rf64', '.bwf'}
OTHER_INPUTS = OTHER_VIDEO | RAW_VIDEO | AUDIO_FILES

PCM = {'pcm_s16le', 'pcm_s16be', 'pcm_s24le', 'pcm_s24be', 'pcm_s32le', 'pcm_s32be', 'pcm_f32le', 'pcm_f32be'}
# Output extension: (muxer, video formats, audio formats). None means any format.
CONTAINERS = {
    '.mkv': ('matroska', None, None),
    '.mp4': ('mp4', {'h264', 'hevc', 'av1', 'vp9', 'mpeg4', 'mpeg2video'},
             {'aac', 'ac3', 'eac3', 'mp3', 'alac', 'flac', 'opus', 'dts'}),
    '.mov': ('mov', {'h264', 'hevc', 'mpeg4', 'mpeg2video', 'mpeg1video', 'prores'},
             {'aac', 'ac3', 'eac3', 'mp3', 'mp2', 'alac', 'dts'} | PCM),
    '.webm': ('webm', {'vp8', 'vp9', 'av1'}, {'vorbis', 'opus'}),
}
# Copied bytes differ between containers only in framing. These filters give one common form to compare.
COMMON_FORM = {
    'h264': ('-bsf:v', 'h264_mp4toannexb,filter_units=remove_types=6|7|8|9'),
    'hevc': ('-bsf:v', 'hevc_mp4toannexb,filter_units=remove_types=32|33|34|35|39|40'),
    'aac': ('-bsf:a', 'aac_adtstoasc'),
    # A raw AV1 stream marks the start of each picture with an empty temporal delimiter, which containers leave out.
    'av1': ('-bsf:v', 'filter_units=remove_types=2'),
}
TEXT_SUBTITLES = {'subrip', 'ass', 'ssa', 'mov_text', 'webvtt', 'text'}
# Track flags that say what a track is for. In sound and subtitles, the last two mean the same thing.
ROLES = ('default', 'dub', 'original', 'comment', 'lyrics', 'karaoke', 'forced', 'hearing_impaired',
         'clean_effects', 'captions', 'visual_impaired', 'descriptions')
DESCRIBED = {'visual_impaired', 'descriptions'}
# Largest difference that is only rounding between container clocks, in seconds.
TOLERANCE = Fraction(1, 10)


# Disc sound that no output holds as it is. It is reformatted to plain little-endian PCM of the same samples.
DISC_PCM = {'pcm_bluray', 'pcm_dvd'}
DISC_PCM_OUTPUTS = {'.mkv', '.mp4', '.mov'}
# Sound with the same length in every frame. Only these can have their times checked against a frame grid.
FIXED_FRAME_SOUND = {'ac3', 'eac3', 'mp2', 'dts'}
# The only messages FFmpeg may print about damage while a transport stream is copied (measured, FFmpeg 9.0.2).
# Anything else at error level still stops the copy.
DAMAGE_MESSAGES = (re.compile(r'Packet corrupt \(stream = (\d+), dts = (-?\d+|NOPTS)\)\.$'),
                   re.compile(r'corrupt input packet in stream (\d+)$'))
MESSAGE = re.compile(r'\[(warning|error|fatal|panic)\] (.*)$')
# A decoder reports damage it meets while FFmpeg probes the start of the stream, and says so at error level. The copy
# does not decode, and the check of every packet afterwards proves the data, so these lines do not stop it (#178 S4).
DECODERS = {'h264', 'hevc', 'mpeg2video', 'mpegvideo', 'mpeg1video', 'mpeg4', 'vc1', 'vp9', 'av1', 'ac3', 'eac3',
            'aac', 'aac_latm', 'mp2', 'mp2float', 'mp3', 'mp3float', 'dca', 'truehd', 'mlp', 'pcm_bluray', 'pcm_dvd'}
DECODER_LINE = re.compile(r'^\[(\w+) @ 0x[0-9a-fA-F]+\] \[')
TRANSPORT_CLOCK = 90000


def disc_pcm_codec(stream):
    """The plain PCM that holds a disc track's samples exactly: 16 bits stay 16, 20 and 24 bits become 24."""
    return 'pcm_s16le' if stream.get('sample_fmt') in {'s16', 's16p'} else 'pcm_s24le'


def is_reformatted(stream, extension):
    return stream.get('codec_name') in DISC_PCM and extension in DISC_PCM_OUTPUTS


def needs_full_workflow(movie):
    """A transport stream with PGS pictures goes through the full workflow, which handles them (E.1 step 7)."""
    return is_transport_stream(movie) and any(
        stream.get('codec_name') == 'hdmv_pgs_subtitle' for stream in movie['streams'])


def is_transport_stream(movie):
    return 'mpegts' in movie.get('format', {}).get('format_name', '').split(',')


def is_program_stream(movie):
    return 'mpeg' in movie.get('format', {}).get('format_name', '').split(',')


def read_messages(stderr):
    """Split FFmpeg's messages into damaged stretches (stream, seconds) and anything that must stop the copy."""
    damaged, stopping = [], []
    for line in stderr.splitlines():
        found = MESSAGE.search(line)
        if not found:
            continue
        level, text = found.groups()
        matched = [pattern.match(text) for pattern in DAMAGE_MESSAGES]
        if matched[0]:
            when = matched[0].group(2)
            damaged.append((int(matched[0].group(1)), None if when == 'NOPTS' else Fraction(int(when), TRANSPORT_CLOCK)))
        elif level in {'error', 'fatal', 'panic'} and not matched[1] and not from_decoder(line):
            stopping.append(line.strip())
    return sorted(set(damaged), key=lambda item: (item[1] is None, item[1] or 0, item[0])), stopping


def from_decoder(line):
    """Whether a message comes from a decoder, such as "[h264 @ 0x…] [error] error while decoding MB"."""
    found = DECODER_LINE.match(line.strip())
    return bool(found) and found.group(1) in DECODERS


def say_damage(damaged):
    """One sentence naming where the recording was damaged, for the log."""
    if not damaged:
        return ''
    unknown = sum(1 for _, time in damaged if time is None)
    times = sorted({time for _, time in damaged if time is not None})
    shown = ', '.join(f'{float(time):.2f} s' for time in times[:10]) + (f' and {len(times) - 10} more' if len(times) > 10 else '')
    if unknown:
        shown = (shown + ' and ' if times else '') + f'{unknown} place(s) whose time is not known'
    return (f'The recording is damaged at {shown}. It is copied exactly as received: nothing was removed or '
            'repaired.')


def timing_repair(times, tolerance=1):
    """Predict the repaired times of one sound track whose frames share a time (E.1 step 7, C.2).

    `times` is a list of (time, length) in the source clock. A frame that shares its time with the next one is
    given its predecessor's time plus its predecessor's length, which is what FFmpeg's `setts` does. Return the
    new times only when every changed frame then lies on the frame grid between its neighbours; return None when
    nothing needs changing, and raise ValueError when a change cannot be proven.
    """
    new = [stamp for stamp, _ in times]
    changed = []
    for number in range(len(times) - 1):
        if times[number][0] is None or times[number + 1][0] is None:
            raise ValueError('a frame has no time')
        if times[number][0] != times[number + 1][0]:
            continue
        if number == 0 or times[number - 1][1] is None:
            raise ValueError('the first frame shares its time')
        new[number] = new[number - 1] + times[number - 1][1]
        before, after = new[number] - new[number - 1], times[number + 1][0] - new[number]
        if before <= 0 or after <= 0 or abs(before - after) > tolerance:
            raise ValueError('the frames do not lie on one grid')
        changed.append(number)
    return (new, changed) if changed else None


def media_tracks(movie):
    return [stream for stream in movie['streams'] if stream['codec_type'] in {'video', 'audio'}
            and not stream.get('disposition', {}).get('attached_pic')]


def plan(movie, extension):
    """Return kept tracks, converted or copied subtitles, and what is left out. Raise when unusable."""
    _, video, audio = CONTAINERS[extension]
    name = extension[1:].upper()
    tracks = media_tracks(movie)
    if not tracks:
        raise RuntimeError('The file has no audio or video that can be read.')
    for track in tracks:
        codec = track.get('codec_name')
        if not codec or codec == 'unknown':
            raise RuntimeError(f'Track {track["index"] + 1} is in a format that cannot be identified.')
        if codec == 'wavpack':
            raise RuntimeError('WavPack audio cannot yet be copied with verification.')
        allowed = video if track['codec_type'] == 'video' else audio
        if allowed is not None and codec not in allowed and not is_reformatted(track, extension):
            raise RuntimeError(f'{name} cannot hold the {codec.upper()} {track["codec_type"]} track without '
                               're-encoding.')
    if extension in {'.mkv', '.webm'}:
        for track in tracks:
            if layout_would_be_lost(track):
                raise RuntimeError(
                    f'Track {track["index"] + 1} is PCM sound laid out as {track["channel_layout"]}. {name} records '
                    'only how many channels PCM has, not where the speakers are, and this layout is not the usual one '
                    'for that many channels, so it would be lost. Choose MP4 or MOV, which keep it.')
    subtitles, left_out = [], []
    # An MKV made from a Matroska file keeps its attached files, which are written back after the copy.
    attachments_stay = extension == '.mkv' and 'matroska' in movie.get('format', {}).get('format_name', '')
    for stream in movie['streams']:
        if attachments_stay and (stream['codec_type'] == 'attachment'
                                 or stream.get('disposition', {}).get('attached_pic')):
            continue
        if stream['codec_type'] == 'subtitle':
            codec = stream.get('codec_name')
            if extension == '.mkv':
                subtitles.append((stream, 'srt' if codec == 'mov_text' else 'copy'))
            elif codec in TEXT_SUBTITLES:
                subtitles.append((stream, 'webvtt' if extension == '.webm' else 'mov_text'))
            else:
                left_out.append(f'picture subtitle track {stream["index"] + 1}')
        elif stream['codec_type'] in {'data', 'attachment'}:
            left_out.append(f'{stream["codec_type"]} track {stream["index"] + 1}')
        elif stream.get('disposition', {}).get('attached_pic'):
            left_out.append('cover art')
    return tracks, subtitles, left_out


# The layouts Matroska's own reading of a channel count gives: PCM laid out like this loses nothing, or only a label, in
# MKV. 5.1 with the side speakers is read back as 5.1 with the back speakers: the same six channels in the same order.
STANDARD_LAYOUTS = {1: {'mono'}, 2: {'stereo'}, 5: {'5.0', '5.0(side)'}, 6: {'5.1', '5.1(side)'}, 8: {'7.1'}}


def layout_would_be_lost(track):
    """PCM whose speaker layout is not the standard one for its number of channels, so that Matroska, which records
    only the number of channels, could not give it back (#178 M1, narrowed in #181). 4.0 and quad, which differ only
    in where the speakers are, are the ambiguous cases."""
    layout = track.get('channel_layout')
    return (track['codec_type'] == 'audio' and str(track.get('codec_name', '')).startswith('pcm_')
            and layout not in (None, 'unknown') and layout not in STANDARD_LAYOUTS.get(track.get('channels'), set()))


# Said when a copy goes through MKV, which does not record 5.1 with side speakers as such.
LABEL_NOTE = ('Track {number}: its speakers are named {layout}. MKV records only the number of channels, which are read '
              'back as the usual layout for that number ({usual}). The channels and their order are the same, only the '
              'name differs.')
# The name each side-speaker layout is read back as.
USUAL_LAYOUTS = {'5.0(side)': 'the usual five-channel layout', '5.1(side)': '5.1 with back speakers'}


def layout_label_changes(track):
    """Whether PCM laid out with the side speakers is read back from MKV with the back speakers (a label only)."""
    return (track['codec_type'] == 'audio' and str(track.get('codec_name', '')).startswith('pcm_')
            and track.get('channel_layout') in ('5.0(side)', '5.1(side)'))


def roles(stream):
    held = {role for role in ROLES if stream.get('disposition', {}).get(role)}
    return held - DESCRIBED | ({'visual_impaired'} if held & DESCRIBED else set())


def lost_roles(before, after, extension):
    """Track flags of the source that the output does not carry, in words."""
    pairs = zip(plan(before, extension)[0], media_tracks(after))
    return [f'{role.replace("_", " ")} flag on track {number}'
            for number, (old, new) in enumerate(pairs, 1) for role in sorted(roles(old) - roles(new))]


def command(ffmpeg, source, partial, movie, extension, tolerant=False, repaired=()):
    """The FFmpeg arguments. `tolerant` copies damaged transport streams as received (messages read afterwards);
    `repaired` holds the source index of each sound track whose duplicate times are repaired."""
    muxer = CONTAINERS[extension][0]
    tracks, subtitles, _ = plan(movie, extension)
    # Older containers may not time every picture, so let FFmpeg fill the gaps.
    arguments = [ffmpeg, '-hide_banner', '-nostats', '-nostdin', '-fflags', '+genpts', '-i', str(source)]
    arguments[1:1] = ['-v', 'level+warning'] if tolerant else ['-v', 'error', '-xerror']
    for stream in tracks + [stream for stream, _ in subtitles]:
        arguments.extend(('-map', f'0:{stream["index"]}'))
    arguments.extend(('-c', 'copy', '-map_metadata', '0', '-map_chapters', '0'))
    for position, stream in enumerate(tracks + [stream for stream, _ in subtitles]):
        if is_reformatted(stream, extension):
            arguments.extend((f'-c:{position}', disc_pcm_codec(stream)))
        if stream['index'] in repaired:
            arguments.extend((f'-bsf:{position}', 'setts=ts=if(eq(PTS\\,NEXT_PTS)\\,PREV_OUTPTS+PREV_OUTDURATION\\,PTS)'))
    for position, (_, codec) in enumerate(subtitles):
        arguments.extend((f'-c:s:{position}', codec))
    # State every track's flags, so that none is added or forgotten.
    for number, stream in enumerate(tracks + [stream for stream, _ in subtitles]):
        held = [role for role in ROLES if stream.get('disposition', {}).get(role)]
        arguments.extend((f'-disposition:{number}', '+'.join(held) or '0'))
    if extension == '.mkv':
        arguments.extend(('-default_mode', 'passthrough'))
    if extension in {'.mp4', '.mov'}:
        arguments.extend(('-strict', 'experimental'))
        videos = [track for track in tracks if track['codec_type'] == 'video']
        for position, track in enumerate(videos):
            # Apple players expect this tag for HEVC.
            if track['codec_name'] == 'hevc':
                arguments.extend((f'-tag:v:{position}', 'hvc1'))
    return arguments + ['-f', muxer, '-n', str(partial)]


def verify(before, after, extension, source_digests, output_digests, source_times, output_times):
    """Every kept track must hold the same compressed data, in the same number of pieces and still in step."""
    tracks, _, _ = plan(before, extension)
    written = media_tracks(after)
    if [track['codec_type'] for track in written] != [track['codec_type'] for track in tracks]:
        raise RuntimeError('The output does not have the expected tracks.')
    starts = []
    for number, (old, new) in enumerate(zip(tracks, written), 1):
        for field in ('codec_name', 'width', 'height', 'sample_rate', 'channels'):
            if field == 'codec_name' and is_reformatted(old, extension) and new.get(field) == disc_pcm_codec(old):
                continue
            if old.get(field) != new.get(field):
                raise RuntimeError(f'Track {number} changed its {field.replace("_", " ")}.')
        if source_digests.get(old['index']) is None or source_digests[old['index']] != output_digests.get(new['index']):
            raise RuntimeError(f'Track {number} does not hold the same ' + ('decoded samples.' if is_reformatted(old, extension) else 'compressed data.'))
        first, last, pieces, untimed = source_times.get(old['index'], (None, None, 0, 0))
        new_first, new_last, new_pieces, new_untimed = output_times.get(new['index'], (None, None, 0, 0))
        if old['codec_type'] == 'video' and pieces != new_pieces:
            raise RuntimeError(f'Track {number} has {new_pieces} pictures instead of {pieces}.')
        if new_untimed:
            raise RuntimeError(f'Track {number} has pieces without a time.')
        if first is not None and new_first is not None:
            starts.append((number, new_first - first))
            if not untimed and abs((new_last - new_first) - (last - first)) > TOLERANCE:
                raise RuntimeError(f'Track {number} changed length.')
    # A whole file may start at a new zero, but its tracks must stay in step with each other.
    for number, shift in starts[1:]:
        if abs(shift - starts[0][1]) > TOLERANCE:
            raise RuntimeError(f'Track {number} moved against track {starts[0][0]}.')
