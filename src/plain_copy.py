# Copy other kinds of media file into MKV, MP4, MOV or WebM without re-encoding.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Which video containers can hold a file's tracks, and how a plain copy is made and checked.

MKV, MP4, M4V and MOV inputs have the full remux workflow. Every other accepted input is copied as
it is: each audio and video track must be one the output can hold, and the result is checked track
by track. Subtitles never decide which outputs are offered: they are converted where possible and
named when they are left out.
"""
from fractions import Fraction

# Inputs with the full workflow.
FULL_INPUTS = {'.mkv', '.mp4', '.m4v', '.mov'}
# Further video files, then raw video streams without a container.
OTHER_VIDEO = {'.mk3d', '.webm', '.ogv', '.mpg', '.mpeg', '.vob', '.ts', '.m2ts', '.mts', '.avi', '.wmv', '.asf',
               '.flv', '.3gp', '.3g2', '.mxf'}
RAW_VIDEO = {'.h264', '.264', '.avc', '.h265', '.265', '.hevc', '.m2v', '.m1v'}
AUDIO_FILES = {'.m4a', '.m4b', '.qta', '.mka', '.weba', '.mp3', '.mp2', '.mpa', '.aac', '.ac3', '.eac3', '.ec3',
               '.ac4', '.dts', '.dtshd', '.thd', '.truehd', '.mlp', '.flac', '.wav', '.aif', '.aiff', '.caf',
               '.wma', '.ogg', '.oga', '.opus', '.vorbis', '.tta'}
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
        if allowed is not None and codec not in allowed:
            raise RuntimeError(f'{name} cannot hold the {codec.upper()} {track["codec_type"]} track without '
                               're-encoding.')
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


def roles(stream):
    held = {role for role in ROLES if stream.get('disposition', {}).get(role)}
    return held - DESCRIBED | ({'visual_impaired'} if held & DESCRIBED else set())


def lost_roles(before, after, extension):
    """Track flags of the source that the output does not carry, in words."""
    pairs = zip(plan(before, extension)[0], media_tracks(after))
    return [f'{role.replace("_", " ")} flag on track {number}'
            for number, (old, new) in enumerate(pairs, 1) for role in sorted(roles(old) - roles(new))]


def command(ffmpeg, source, partial, movie, extension):
    muxer = CONTAINERS[extension][0]
    tracks, subtitles, _ = plan(movie, extension)
    # Older containers may not time every picture, so let FFmpeg fill the gaps.
    arguments = [ffmpeg, '-v', 'error', '-xerror', '-nostdin', '-fflags', '+genpts', '-i', str(source)]
    for stream in tracks + [stream for stream, _ in subtitles]:
        arguments.extend(('-map', f'0:{stream["index"]}'))
    arguments.extend(('-c', 'copy', '-map_metadata', '0', '-map_chapters', '0'))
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
            if old.get(field) != new.get(field):
                raise RuntimeError(f'Track {number} changed its {field.replace("_", " ")}.')
        if source_digests.get(old['index']) is None or source_digests[old['index']] != output_digests.get(new['index']):
            raise RuntimeError(f'Track {number} does not hold the same compressed data.')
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
