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
# The exact methods joins can use. Lossless re-compression is not built yet, so an MKV start between keyframes moves
# back to the keyframe before.
BUILT = frozenset({LEAD_IN})
ADVICE = ' Choose MP4 or MOV for an exact start.'


def _early(early, keyframe):
    return f'it starts {early} frame(s) early, at keyframe {keyframe}.'


def _unsupported(frame, early, keyframe):
    return (f'Frame {frame} is not a keyframe. Exact starts are available for H.264 and HEVC video, so this '
            f'section starts {early} frame(s) early, at keyframe {keyframe}.')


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
                        reordered=False, first_frame=0, obstacle=None):
    """How the section from start to end (seconds from the clip's first picture) can begin.

    packets is the video track's table in stored order; dolby is its Dolby Vision configuration, if any;
    encoder and appender say whether FFmpeg's x265 encoder and MKVToolNix are there; reordered says that
    pairing tracks changes their order, which only FFmpeg's joining handles. first_frame is the number of
    pictures shown before the table's first, where it holds only part of the video; messages count from the
    video's first picture, while the positions returned count from the table's. obstacle says, in words, why this
    join cannot hide pictures before this clip's start, or is None.
    Returns {method, message, notice, wanted, first_key, next_key, frames, elsewhere}; notice is the letter the
    design gives the message (section 2), or None. elsewhere says that MP4 or MOV would start this section exactly.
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
    codec = video.get('codec_name')
    records = dolby or any(item.get('side_data_type') == 'DOVI configuration record'
                           for item in video.get('side_data_list', []))
    held_back = codec in {'h264', 'hevc'} and reordered_pictures(video, packets)
    elsewhere = codec in {'h264', 'hevc'} and not (records or held_back or obstacle)
    result = {'method': COPY, 'message': '', 'notice': None, 'wanted': wanted, 'first_key': first_key,
              'next_key': next_key, 'frames': 0, 'elsewhere': elsewhere}
    advice = ADVICE if elsewhere else ''
    frame, keyframe = first_frame + wanted + 1, first_frame + first_key + 1
    early = wanted - first_key
    if not start or shown[wanted]['key'] or early <= 0:
        return result

    def fallback(notice, message):
        result.update(method=KEYFRAME, notice=notice, message=message, frames=early)
        return result

    # Until Dolby Vision clips join correctly (#74), their sections start on a keyframe.
    if records:
        return fallback('F', f'Frame {frame} is not a keyframe. Exact starts for Dolby Vision video wait for a fix '
                        f'to how Dolby Vision clips are joined (#74), so {_early(early, keyframe)}')
    if extension == '.mkv' and reordered:
        return fallback('G', f'Frame {frame} is not a keyframe. These clips\' tracks have to be paired in a '
                        'different order, and that kind of MKV join cannot carry an exact start, so '
                        f'{_early(early, keyframe)}{advice}')
    # Until a person has watched such joins in QuickTime Player, Apple's reader having stalled on some of them: H.264
    # (E17 h) and, measured when lead-ins were switched on, HEVC too.
    if extension in QUICKTIME and held_back:
        kind = 'H.264' if codec == 'h264' else 'HEVC'
        return fallback('K', f'Frame {frame} is not a keyframe. Exact starts for {kind} video with B-frames in MP4 or '
                        'MOV are not yet confirmed to play smoothly in Apple\'s players, so this section starts '
                        f'{early} frame(s) early, at keyframe {keyframe}.')
    if extension in QUICKTIME and codec in {'h264', 'hevc'}:
        if obstacle:
            return fallback('L', f'Frame {frame} is not a keyframe. An exact start is not available because '
                            f'{obstacle}, so {_early(early, keyframe)}')
        result.update(method=LEAD_IN, frames=early, message=(
            f'Frame {frame} is not a keyframe. The join keeps the {early} frame(s) before it hidden, so this section '
            f'starts exactly at frame {frame}. Nothing is re-encoded. That was exact in tests with Apple\'s video '
            'reader and with FFmpeg, which players such as IINA are built on. VLC may show a frame or two of the hidden part '
            'where the section starts.'))
        return result
    if extension == '.mkv' and codec == 'hevc':
        next_time = None if next_key is None else shown[next_key]['pts']
        end_time = None if end is None else origin + end
        if reason := _reason_against_recompression(video, next_time, end_time):
            return fallback('B', f'Frame {frame} is not a keyframe, and this video {reason}, so it cannot be started '
                            f'exactly in MKV yet: {_early(early, keyframe)}{advice}')
        if not encoder or not appender:
            return fallback('D', 'An exact start in MKV needs FFmpeg with the x265 encoder and MKVToolNix. Use Set Up '
                            f'Tools, or choose MP4 or MOV. For now {_early(early, keyframe)}')
        result.update(method=RECOMPRESS, frames=next_key - wanted)
        return result
    if extension == '.mkv' and codec == 'h264':
        return fallback('C', f'Frame {frame} is not a keyframe. An exact H.264 start in MKV would need a kind of '
                        f'H.264 that common players decode wrongly, so {_early(early, keyframe)}{advice}')
    return fallback('A', _unsupported(frame, early, keyframe))


def as_built(choice, first_frame=0):
    """The choice as a join carries it out today. Lossless re-compression is not built yet, so a start that would use
    it moves back to the keyframe, and the message says only what happens. first_frame is as for
    choose_start_method.
    """
    unbuilt = choice['method'] == RECOMPRESS and RECOMPRESS not in BUILT
    # Notice D offers tools for an exact start in MKV, which joins cannot make with them either.
    if not unbuilt and not (choice['notice'] == 'D' and RECOMPRESS not in BUILT):
        return choice
    early = choice['wanted'] - choice['first_key']
    return dict(choice, method=KEYFRAME, frames=early, message=(
        f'Frame {first_frame + choice["wanted"] + 1} is not a keyframe, so this section starts {early} frame(s) '
        f'early, at keyframe {first_frame + choice["first_key"] + 1}. Exact starts in MKV are not available yet.'
        + (ADVICE if choice['elsewhere'] else '')))
