# Decide how a trimmed section can start on exactly the chosen picture.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The rules of docs/plans/exact-starts.md (#65, D-038, D-040, D-047). Nothing here touches a file.

Times in a packet table are the file's own. 'wanted', 'first_key' and 'next_key' are positions of
pictures in display order, counted from 0.
"""
from fractions import Fraction

QUICKTIME = {'.mp4', '.mov'}
RECOMPRESS_PIXEL_FORMATS = {'yuv420p', 'yuv420p10le'}
# Allowance for rounding between the typed time and a picture's own time.
SLACK = Fraction(1, 1000)

COPY, LEAD_IN, RECOMPRESS, KEYFRAME = 'copy', 'lead-in', 'recompress', 'keyframe'


def _early(wanted, first_key):
    return (f'it starts {wanted - first_key} frame(s) early, at keyframe {first_key + 1}.')


def _unsupported(wanted, first_key):
    return (f'Frame {wanted + 1} is not a keyframe. Exact starts are available for H.264 and HEVC video, so this '
            f'section starts {wanted - first_key} frame(s) early, at keyframe {first_key + 1}.')


def _reason_against_recompression(video, next_time, end_time):
    pixels = video.get('pix_fmt') or ''
    if pixels not in RECOMPRESS_PIXEL_FORMATS:
        if '422' in pixels or '444' in pixels:
            return 'uses 4:2:2 or 4:4:4 colour'
        if '12' in pixels.replace('yuv420p', ''):
            return 'is 12-bit'
        return f'uses the picture format {pixels or "that cannot be identified"}'
    if video.get('field_order') not in (None, 'progressive', 'unknown'):
        return 'is interlaced'
    if next_time is None or (end_time is not None and next_time >= end_time - SLACK):
        return 'ends before its next keyframe'
    return None


def reordered_pictures(video, packets):
    """Whether the video has B-frames: FFmpeg says so, or a picture is stored before one that is shown earlier."""
    return (int(video.get('has_b_frames') or 0) > 0
            or any(later['pts'] < earlier['pts'] for earlier, later in zip(packets, packets[1:])))


def choose_start_method(video, extension, packets, start, end, dolby=None, encoder=True, appender=True,
                        reordered=False):
    """How the section from start to end (seconds from the clip's first picture) can begin.

    packets is the video track's table in stored order; dolby is its Dolby Vision configuration, if any;
    encoder and appender say whether FFmpeg's x265 encoder and MKVToolNix are there; reordered says that
    pairing tracks changes their order, which only FFmpeg's joining handles.
    Returns {method, message, wanted, first_key, next_key, frames}.
    """
    shown = sorted(packets, key=lambda packet: packet['pts'])
    origin = shown[0]['pts']
    keys = [position for position, packet in enumerate(shown) if packet['key']]
    if not keys:
        raise ValueError('The video has no keyframes to cut at.')
    at = origin + (start or 0) + SLACK
    wanted = max((position for position, packet in enumerate(shown) if packet['pts'] <= at), default=0)
    earlier = [position for position in keys if shown[position]['pts'] <= at]
    first_key = earlier[-1] if earlier else keys[0]
    next_key = next((position for position in keys if position > wanted), None)
    result = {'method': COPY, 'message': '', 'wanted': wanted, 'first_key': first_key, 'next_key': next_key,
              'frames': 0}
    if not start or shown[wanted]['key']:
        return result

    def fallback(message):
        result.update(method=KEYFRAME, message=message, frames=wanted - first_key)
        return result

    codec = video.get('codec_name')
    records = dolby or any(item.get('side_data_type') == 'DOVI configuration record'
                           for item in video.get('side_data_list', []))
    # Until Dolby Vision clips join correctly (#74), their sections start on a keyframe.
    if records:
        return fallback(f'Frame {wanted + 1} is not a keyframe. Exact starts for Dolby Vision video wait for a fix '
                        f'to how Dolby Vision clips are joined (#74), so {_early(wanted, first_key)}')
    if extension == '.mkv' and reordered:
        return fallback(f'Frame {wanted + 1} is not a keyframe. These clips\' tracks have to be paired in a '
                        'different order, and that kind of MKV join cannot carry an exact start, so '
                        f'{_early(wanted, first_key)} Choose MP4 or MOV for an exact start.')
    # Until a person has watched such joins in QuickTime Player (run plan section 6), Apple's reader having
    # stalled on some of them (E17 h). Joins use no lead-ins until package P08.
    if extension in QUICKTIME and codec == 'h264' and reordered_pictures(video, packets):
        return fallback(f'Frame {wanted + 1} is not a keyframe. Exact starts for H.264 video with B-frames in MP4 or '
                        'MOV are not yet confirmed to play smoothly in Apple\'s players, so this section starts '
                        f'{wanted - first_key} frame(s) early, at keyframe {first_key + 1}.')
    if extension in QUICKTIME and codec in {'h264', 'hevc'}:
        result.update(method=LEAD_IN, frames=wanted - first_key)
        return result
    if extension == '.mkv' and codec == 'hevc':
        next_time = None if next_key is None else shown[next_key]['pts']
        end_time = None if end is None else origin + end
        if reason := _reason_against_recompression(video, next_time, end_time):
            return fallback(f'Frame {wanted + 1} is not a keyframe, and this video {reason}, so it cannot be started '
                            f'exactly in MKV yet: {_early(wanted, first_key)} Choose MP4 or MOV for an exact start.')
        if not encoder or not appender:
            return fallback('An exact start in MKV needs FFmpeg with the x265 encoder and MKVToolNix. Use Set Up '
                            f'Tools, or choose MP4 or MOV. For now {_early(wanted, first_key)}')
        result.update(method=RECOMPRESS, frames=next_key - wanted)
        return result
    if extension == '.mkv' and codec == 'h264':
        return fallback(f'Frame {wanted + 1} is not a keyframe. An exact H.264 start in MKV would need a kind of '
                        f'H.264 that common players decode wrongly, so {_early(wanted, first_key)} Choose MP4 or '
                        'MOV for an exact start.')
    return fallback(_unsupported(wanted, first_key))
