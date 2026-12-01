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
# What the user asked for in Settings, or for one section: the app's own choice, or one method first.
AUTOMATIC = 'automatic'
# Automatic re-compresses at most this many pictures in MP4 or MOV, in the space below, and otherwise hides a
# lead-in instead (docs/plans/exact-starts.md 4.11). MKV has no lead-in to fall back to, so it has no limit.
MAX_RUN_PICTURES = 250
MAX_RUN_BYTES = 2_000_000_000
APPLE_PICTURES = 60  # pictures Apple's decoder checks within its base limit; see lead_in_checks.apple_limit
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


# Room for re-compressing pictures without loss: about half their uncompressed size, in each of three staged files.
def run_bytes(video, pictures):
    deep = 2 if '10' in str(video.get('pix_fmt')).replace('yuv420p', '') else 1
    return int(pictures * (video.get('width') or 0) * (video.get('height') or 0) * Fraction(3, 2) * deep
               * Fraction(3, 2))


def reordered_pictures(video, packets):
    """Whether the video has B-frames: FFmpeg says so, or a picture is stored before one that is shown earlier."""
    return (int(video.get('has_b_frames') or 0) > 0
            or any(later['pts'] < earlier['pts'] for earlier, later in zip(packets, packets[1:])))


def choose_start_method(video, extension, packets, start, end, dolby=None, encoder=True, appender=True,
                        reordered=False, first_frame=0, obstacle=None, append_obstacle=None, prefer=AUTOMATIC):
    """How the section from start to end (seconds from the clip's first picture) can begin.

    packets is the video track's table in stored order; dolby is its Dolby Vision configuration, if any;
    encoder and appender say whether FFmpeg's x265 encoder and MKVToolNix are there; reordered says that
    pairing tracks changes their order, which only FFmpeg's joining handles. first_frame is the number of
    pictures shown before the table's first, where it holds only part of the video; messages count from the
    video's first picture, while the positions returned count from the table's. obstacle says, in words, why this
    join cannot hide pictures before this clip's start, or is None; append_obstacle says why MKVToolNix cannot
    append this join, which a re-compressed start relies on, or is None. prefer is the method the user asked
    for, by Settings or for this section: AUTOMATIC, LEAD_IN, RECOMPRESS or KEYFRAME; one that cannot be used is
    passed over for the next in the chain re-compression, lead-in, keyframe start (D-050).
    Returns {method, message, notice, wanted, first_key, next_key, frames, elsewhere, alternative, passed_over};
    alternative is the choice to fall back on if a re-compressed start fails in MP4 or MOV (a lead-in), or None;
    passed_over says in words why re-compression was not used, or is None. notice is the letter the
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
              'next_key': next_key, 'frames': 0, 'elsewhere': elsewhere, 'alternative': None,
              'passed_over': None, 'preference_note': None}
    advice = ADVICE if elsewhere else ''
    frame, keyframe = first_frame + wanted + 1, first_frame + first_key + 1
    early = wanted - first_key
    if not start or shown[wanted]['key'] or early <= 0:
        return result

    def fallback(notice, message):
        result.update(method=KEYFRAME, notice=notice, message=message, frames=early)
        return result

    if prefer == KEYFRAME:
        return fallback('S', f'Frame {frame} is not a keyframe. You asked for sections to start at a keyframe, so '
                        f'{_early(early, keyframe)}')
    # Until Dolby Vision clips join correctly (#74), their sections start on a keyframe.
    if records:
        return fallback('F', f'Frame {frame} is not a keyframe. Exact starts for Dolby Vision video wait for a fix '
                        f'to how Dolby Vision clips are joined (#74), so {_early(early, keyframe)}')
    if extension == '.mkv' and reordered:
        return fallback('G', f'Frame {frame} is not a keyframe. These clips\' tracks have to be paired in a '
                        'different order, and that kind of MKV join cannot carry an exact start, so '
                        f'{_early(early, keyframe)}{advice}')
    if extension in QUICKTIME and codec in {'h264', 'hevc'}:
        # Until a person has watched such joins in QuickTime Player, Apple's reader having stalled on some of them:
        # H.264 (E17 h) and, measured when lead-ins were switched on, HEVC too. This is about hidden pictures; a
        # re-compressed start hides none.
        kind = 'H.264' if codec == 'h264' else 'HEVC'
        lead = None
        if held_back:
            lead = ('K', f'Frame {frame} is not a keyframe. Exact starts for {kind} video with B-frames in MP4 or '
                    'MOV are not yet confirmed to play smoothly in Apple\'s players, so this section starts '
                    f'{early} frame(s) early, at keyframe {keyframe}.')
        elif obstacle:
            lead = ('L', f'Frame {frame} is not a keyframe. An exact start is not available because '
                    f'{obstacle}, so {_early(early, keyframe)}')
        lead_choice = None
        if not lead:
            lead_choice = dict(result, method=LEAD_IN, frames=early, message=(
                f'Frame {frame} is not a keyframe. The join keeps the {early} frame(s) before it hidden, so this '
                f'section starts exactly at frame {frame}. Nothing is re-encoded. That was exact in tests with Apple\'s '
                'video reader and with FFmpeg, which players such as IINA are built on. VLC may show a frame or two of '
                'the hidden part where the section starts.'))
        recompress, passed_over = None, None
        if codec == 'hevc':
            next_time = None if next_key is None else shown[next_key]['pts']
            end_time = None if end is None else origin + end
            count = 0 if next_key is None else next_key - wanted
            why = _reason_against_recompression(video, next_time, end_time)
            if why:
                why = f'this video {why}'
            elif obstacle:
                why = obstacle
            elif append_obstacle:
                why = append_obstacle
            elif reordered:
                why = 'the tracks have to be paired in a different order'
            elif not encoder or not appender:
                why = 'it needs FFmpeg with the x265 encoder and MKVToolNix'
            elif prefer != RECOMPRESS and count > MAX_RUN_PICTURES:
                why = f'{count} pictures would be re-compressed, and Automatic re-compresses at most {MAX_RUN_PICTURES}'
            elif prefer != RECOMPRESS and run_bytes(video, count) > MAX_RUN_BYTES:
                why = 'it would need more than 2 GB of space'
            if not why:
                # Asked for by preference, so the limits do not hold. Say what that costs (#170 point 6).
                long_run = count > MAX_RUN_PICTURES or run_bytes(video, count) > MAX_RUN_BYTES
                recompress = dict(result, method=RECOMPRESS, frames=count, alternative=lead_choice, message=(
                    f'Frame {frame} is not a keyframe. The join re-compresses frames {frame} to {frame + count - 1} '
                    f'({count} frame(s)) without any loss of quality and copies the rest, so this section starts '
                    f'exactly at frame {frame}. It plays exactly in Apple\'s players, FFmpeg-based players such as '
                    'IINA, and VLC. Where that cannot be done or checked, for example for frames that carry HDR10+ '
                    'or caption data, the join uses '
                    + (f'a hidden lead-in of {early} frame(s) instead.' if lead_choice else
                       f'keyframe {keyframe} instead and says so.')),
                    preference_note=('this run is long: encoding it takes a while, and if Apple\'s decoder cannot check '
                                     'it in time (60 seconds, and a quarter second more for each picture over '
                                     f'{APPLE_PICTURES}) the join gives way to the next method only after that '
                                     'work' if long_run else None))
            elif prefer in (RECOMPRESS, AUTOMATIC):
                passed_over = why
        first, second = (lead_choice, recompress) if prefer == LEAD_IN else (recompress, lead_choice)
        chosen = first or second
        if chosen:
            # The method the user asked for could not be used: say why (D-072 rules out doing it silently).
            note = None
            if prefer == LEAD_IN and chosen is recompress:
                note = ('its video has B-frames, and hidden lead-ins are not yet confirmed to play smoothly in '
                        'Apple\'s players' if held_back else obstacle)
                note = f'a hidden lead-in was asked for but not used, because {note}' if note else None
            elif prefer == RECOMPRESS and chosen is lead_choice:
                note = ('H.264 cannot be re-compressed in a way common players show correctly' if codec == 'h264'
                        else passed_over)
                note = f're-compression was asked for but not used, because {note}' if note else None
            result.update(chosen, passed_over=passed_over, preference_note=note or chosen.get('preference_note'))
            return result
        return fallback(*(lead or ('L', f'Frame {frame} is not a keyframe, so {_early(early, keyframe)}')))
    if extension == '.mkv' and codec == 'hevc':
        next_time = None if next_key is None else shown[next_key]['pts']
        end_time = None if end is None else origin + end
        if reason := _reason_against_recompression(video, next_time, end_time):
            return fallback('B', f'Frame {frame} is not a keyframe, and this video {reason}, so it cannot be started '
                            f'exactly in MKV yet: {_early(early, keyframe)}{advice}')
        if append_obstacle:
            return fallback('M', f'Frame {frame} is not a keyframe. An exact start in MKV is not available because '
                            f'{append_obstacle}, so {_early(early, keyframe)}')
        if not encoder or not appender:
            return fallback('D', 'An exact start in MKV needs FFmpeg with the x265 encoder and MKVToolNix. Use Set Up '
                            f'Tools, or choose MP4 or MOV. For now {_early(early, keyframe)}')
        count = next_key - wanted
        result.update(method=RECOMPRESS, frames=count, message=(
            f'Frame {frame} is not a keyframe. The join re-compresses frames {frame} to {frame + count - 1} ({count} '
            'frame(s)) without any loss of quality and copies the rest, so this section starts exactly at frame '
            f'{frame}. Where that cannot be done or checked, for example for frames that carry HDR10+ or caption '
            f'data, it starts at keyframe {first_frame + first_key + 1} instead, and the join says so.'))
        return result
    if extension == '.mkv' and codec == 'h264':
        return fallback('C', f'Frame {frame} is not a keyframe. An exact H.264 start in MKV would need a kind of '
                        f'H.264 that common players decode wrongly, so {_early(early, keyframe)}{advice}')
    return fallback('A', _unsupported(frame, early, keyframe))

