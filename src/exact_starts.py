# Decide how a trimmed section can start on exactly the chosen picture.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Where it fits: the trim (section cut) feature of the remux worker asks choose_start_method() how a section can
# begin on exactly the chosen picture. The answer names the method (copy, lead-in, re-compress or keyframe), a
# lettered notice and a message for the person; the callers then build the joined file accordingly and fall back
# to result['alternative'] if a re-compressed start fails in MP4 or MOV. Everything here is a pure decision on
# numbers and ffprobe records, so it is tested without media files.

"""The rules of docs/plans/exact-starts.md (#65, D-038, D-040, D-047). Nothing here touches a file.

Times in a packet table are the file's own. 'wanted', 'first_key' and 'next_key' are positions of
pictures in display order, counted from 0.
"""
# Fraction keeps picture times exact (no floating-point rounding) when comparing them (https://docs.python.org/3/library/fractions.html).
from fractions import Fraction

# Output containers of the QuickTime family (MP4 and MOV), which can hide a lead-in using an edit list.
QUICKTIME = {'.mp4', '.mov'}
# Pixel formats the x265 re-compression path can handle without loss: 4:2:0 chroma at 8 or 10 bits.
RECOMPRESS_PIXEL_FORMATS = {'yuv420p', 'yuv420p10le'}
# Allowance for rounding between the typed time and a picture's own time.
SLACK = Fraction(1, 1000)

# The four ways a section can start (the 'method' in the result): copy as it is (already exact), hide a lead-in of earlier pictures, re-compress the pictures before the next keyframe, or start early at the keyframe. The words are shown in logs and used by callers, so they are fixed.
COPY, LEAD_IN, RECOMPRESS, KEYFRAME = 'copy', 'lead-in', 'recompress', 'keyframe'
# What the user asked for in Settings, or for one section: the app's own choice, or one method first.
AUTOMATIC = 'automatic'
# Automatic re-compresses at most this many pictures in MP4 or MOV, in the space below, and otherwise hides a
# lead-in instead (docs/plans/exact-starts.md 4.11). MKV has no lead-in to fall back to, so it has no limit.
# Most pictures Automatic will re-compress.
MAX_RUN_PICTURES = 250
# Most working space (2 GB) Automatic will use for re-compressing, estimated by run_bytes().
MAX_RUN_BYTES = 2_000_000_000
# Used only in a message about a long re-compressed run.
APPLE_PICTURES = 60  # pictures Apple's decoder checks within its base limit; see lead_in_checks.apple_limit
# Added to messages when MP4 or MOV would give an exact start; it starts with a space so it can be appended.
ADVICE = ' Choose MP4 or MOV for an exact start.'


# Message ending shared by the keyframe fallbacks: how many pictures early the section starts, and at which keyframe (counted from 1).
def _early(early, keyframe):
    return f'it starts {early} frame(s) early, at keyframe {keyframe}.'


# Message for a codec that exact starts do not support (anything but H.264 and HEVC).
def _unsupported(frame, early, keyframe):
    return (f'Frame {frame} is not a keyframe. Exact starts are available for H.264 and HEVC video, so this '
            f'section starts {early} frame(s) early, at keyframe {keyframe}.')


# Why a section cannot be re-compressed, in words that follow 'this video', or None when it can. video: the video stream's ffprobe record; next_time: the display time of the next keyframe, or None if there is none; end_time: where the section ends, or None. Order of tests: picture format, interlacing, then whether the section ends before the next keyframe (in which case the pictures to re-compress would run past its end).
def _reason_against_recompression(video, next_time, end_time):
    # The pixel format name, such as yuv420p; empty if unknown.
    pixels = video.get('pix_fmt') or ''
    # Not 8 or 10 bit 4:2:0: say which part is the problem.
    if pixels not in RECOMPRESS_PIXEL_FORMATS:
        # More colour detail than 4:2:0.
        if '422' in pixels or '444' in pixels:
            return 'uses 4:2:2 or 4:4:4 colour'
        # A 12-bit format (the replace stops 'yuv420p' itself being misread).
        if '12' in pixels.replace('yuv420p', ''):
            return 'is 12-bit'
        # Any other format, named if known.
        return f'uses the picture format {pixels or "that cannot be identified"}'
    # Interlaced video (fields, not whole pictures) cannot be re-compressed this way.
    if video.get('field_order') not in (None, 'progressive', 'unknown'):
        return 'is interlaced'
    # No next keyframe, or the section ends before it, within SLACK: there is nothing safe to re-compress to.
    if next_time is None or (end_time is not None and next_time >= end_time - SLACK):
        return 'ends before its next keyframe'
    # No reason against.
    return None


# Room for re-compressing pictures without loss: about half their uncompressed size, in each of three staged files.
# Estimates the working space in bytes to re-compress `pictures` pictures: width x height x 1.5 bytes (4:2:0) x 2 for 10-bit x 1.5. Returns an int; missing width or height count as 0.
def run_bytes(video, pictures):
    # 2 for a 10-bit format (the replace stops 'yuv420p' matching '10'), otherwise 1.
    deep = 2 if '10' in str(video.get('pix_fmt')).replace('yuv420p', '') else 1
    return int(pictures * (video.get('width') or 0) * (video.get('height') or 0) * Fraction(3, 2) * deep
               * Fraction(3, 2))


# packets: the packet table (dicts with 'pts', the display time).
def reordered_pictures(video, packets):
    """Whether the video has B-frames: FFmpeg says so, or a picture is stored before one that is shown earlier."""
    # Either FFmpeg's own flag, or any packet whose display time is earlier than the one stored before it (zip pairs each packet with the next).
    return (int(video.get('has_b_frames') or 0) > 0
            or any(later['pts'] < earlier['pts'] for earlier, later in zip(packets, packets[1:])))


# The decision function of this module (see its docstring). It first locates the wanted picture and its keyframes in display order, returns at once when the start is already exact, and otherwise walks the rules for the container and codec: keyframe preference, MKV with reordered tracks, MP4/MOV with H.264 or HEVC (lead-in or re-compression), MKV HEVC (re-compression), MKV H.264 and everything else (keyframe). Each result carries a lettered notice (see docs/plans/exact-starts.md). It raises ValueError when the video has no keyframes.
def choose_start_method(video, extension, packets, start, end, encoder=True, appender=True,
                        reordered=False, first_frame=0, obstacle=None, append_obstacle=None, prefer=AUTOMATIC):
    """How the section from start to end (seconds from the clip's first picture) can begin.

    packets is the video track's table in stored order; encoder and appender say whether FFmpeg's x265 encoder and MKVToolNix are there; reordered says that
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
    # Packets in display order (by pts); positions below count in this order.
    shown = sorted(packets, key=lambda packet: packet['pts'])
    # The first picture's time: section times are measured from it.
    origin = shown[0]['pts']
    # Display positions of the keyframes.
    keys = [position for position, packet in enumerate(shown) if packet['key']]
    # Without a keyframe nothing can be cut.
    if not keys:
        raise ValueError('The video has no keyframes to cut at.')
    # The wanted time on the file's clock; SLACK forgives rounding in the typed time.
    at = origin + (start or 0) + SLACK
    # The last picture shown at or before that time (0 when none).
    wanted = max((position for position, packet in enumerate(shown) if packet['pts'] <= at), default=0)
    # Keyframes at or before the wanted time.
    earlier = [position for position in keys if shown[position]['pts'] <= at]
    # The nearest keyframe at or before it (the first keyframe if none).
    first_key = earlier[-1] if earlier else keys[0]
    # The first keyframe after the wanted picture, or None.
    next_key = next((position for position in keys if position > wanted), None)
    # The video codec's name from ffprobe.
    codec = video.get('codec_name')
    # True for H.264 or HEVC with B-frames: their pictures are stored out of display order.
    held_back = codec in {'h264', 'hevc'} and reordered_pictures(video, packets)
    # True when MP4 or MOV could start this section exactly (used for the advice sentence).
    elsewhere = codec in {'h264', 'hevc'} and not (held_back or obstacle)
    # The answer, starting as 'copy as it is'; the branches below change it. (The key preference_note is returned too, though the docstring does not list it.)
    result = {'method': COPY, 'message': '', 'notice': None, 'wanted': wanted, 'first_key': first_key,
              'next_key': next_key, 'frames': 0, 'elsewhere': elsewhere, 'alternative': None,
              'passed_over': None, 'preference_note': None}
    # Mention MP4 or MOV only when it would really help.
    advice = ADVICE if elsewhere else ''
    # Frame numbers for messages: counted from 1 from the video's first picture, which first_frame corrects for when the table holds only part of the video.
    frame, keyframe = first_frame + wanted + 1, first_frame + first_key + 1
    # How many pictures before the wanted one the keyframe is.
    early = wanted - first_key
    # Already exact: no start was asked for, the wanted picture is a keyframe, or there is no keyframe before it to start early at. Copy as it is.
    if not start or shown[wanted]['key'] or early <= 0:
        return result

    # Local helper: choose the keyframe start, with the lettered notice and message, and return the shared result.
    def fallback(notice, message):
        result.update(method=KEYFRAME, notice=notice, message=message, frames=early)
        return result

    # The user asked for keyframe starts: honour it and say so.
    if prefer == KEYFRAME:
        return fallback('S', f'Frame {frame} is not a keyframe. You asked for sections to start at a keyframe, so '
                        f'{_early(early, keyframe)}')
    # MKV joins that need tracks paired in another order cannot carry an exact start.
    if extension == '.mkv' and reordered:
        return fallback('G', f'Frame {frame} is not a keyframe. These clips\' tracks have to be paired in a '
                        'different order, and that kind of MKV join cannot carry an exact start, so '
                        f'{_early(early, keyframe)}{advice}')
    # MP4 or MOV with H.264 or HEVC: a hidden lead-in and, for HEVC, re-compression are both possible.
    if extension in QUICKTIME and codec in {'h264', 'hevc'}:
        # Until a person has watched such joins in QuickTime Player, Apple's reader having stalled on some of them:
        # H.264 (E17 h) and, measured when lead-ins were switched on, HEVC too. This is about hidden pictures; a
        # re-compressed start hides none.
        # The codec's name for messages.
        kind = 'H.264' if codec == 'h264' else 'HEVC'
        # Becomes a (notice, message) pair when a lead-in cannot be used.
        lead = None
        # B-frames: lead-ins are not yet confirmed to play smoothly in Apple's players.
        if held_back:
            lead = ('K', f'Frame {frame} is not a keyframe. Exact starts for {kind} video with B-frames in MP4 or '
                    'MOV are not yet confirmed to play smoothly in Apple\'s players, so this section starts '
                    f'{early} frame(s) early, at keyframe {keyframe}.')
        # Another reason given by the caller why this join cannot hide pictures.
        elif obstacle:
            lead = ('L', f'Frame {frame} is not a keyframe. An exact start is not available because '
                    f'{obstacle}, so {_early(early, keyframe)}')
        # The lead-in result, built only when it is allowed.
        lead_choice = None
        # Lead-in is allowed: prepare its result as a copy of `result` with the method and message changed (dict(result, ...) copies and overrides).
        if not lead:
            lead_choice = dict(result, method=LEAD_IN, frames=early, message=(
                f'Frame {frame} is not a keyframe. The join keeps the {early} frame(s) before it hidden, so this '
                f'section starts exactly at frame {frame}. Nothing is re-encoded. That was exact in tests with Apple\'s '
                'video reader and with FFmpeg, which players such as IINA are built on. VLC may show a frame or two of '
                'the hidden part where the section starts.'))
        # The re-compression result, and the words for why it was not used.
        recompress, passed_over = None, None
        # Only HEVC can be re-compressed (H.264 re-compression is not done: see the note for it below).
        if codec == 'hevc':
            # Display time of the next keyframe, if any.
            next_time = None if next_key is None else shown[next_key]['pts']
            # Where the section ends on the file's clock, if it has an end.
            end_time = None if end is None else origin + end
            # How many pictures would be re-compressed: from the wanted one up to the next keyframe.
            count = 0 if next_key is None else next_key - wanted
            # Look for a reason, in order, why not to re-compress; the first found wins.
            why = _reason_against_recompression(video, next_time, end_time)
            # From the video itself: phrase it as 'this video ...'.
            if why:
                why = f'this video {why}'
            # The join's own obstacle, in the caller's words.
            elif obstacle:
                why = obstacle
            # MKVToolNix cannot append this join, which a re-compressed start relies on.
            elif append_obstacle:
                why = append_obstacle
            # Reordered tracks only FFmpeg's joining handles.
            elif reordered:
                why = 'the tracks have to be paired in a different order'
            # A tool is missing.
            elif not encoder or not appender:
                why = 'it needs FFmpeg with the x265 encoder and MKVToolNix'
            # Automatic limits (they do not apply when the user asked for re-compression).
            elif prefer != RECOMPRESS and count > MAX_RUN_PICTURES:
                why = f'{count} pictures would be re-compressed, and Automatic re-compresses at most {MAX_RUN_PICTURES}'
            elif prefer != RECOMPRESS and run_bytes(video, count) > MAX_RUN_BYTES:
                why = 'it would need more than 2 GB of space'
            # Re-compression is possible.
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
            # Not possible; remember why, so it can be explained, but only when re-compression was wanted or is automatic.
            elif prefer in (RECOMPRESS, AUTOMATIC):
                passed_over = why
        # The order to try: the user's preferred method first, else re-compression, then the lead-in.
        first, second = (lead_choice, recompress) if prefer == LEAD_IN else (recompress, lead_choice)
        # The first method that exists (a missing one is None).
        chosen = first or second
        # A method can be used.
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
            # Copy the chosen answer into result, with the reason re-compression was passed over and the preference note.
            result.update(chosen, passed_over=passed_over, preference_note=note or chosen.get('preference_note'))
            return result
        # Neither method is possible: start at the keyframe, with the reason found for the lead-in or a general one (the * unpacks the pair into the two arguments).
        return fallback(*(lead or ('L', f'Frame {frame} is not a keyframe, so {_early(early, keyframe)}')))
    # MKV with HEVC: only re-compression gives an exact start (there is no lead-in in MKV).
    if extension == '.mkv' and codec == 'hevc':
        next_time = None if next_key is None else shown[next_key]['pts']
        end_time = None if end is None else origin + end
        # The walrus operator := assigns and tests in one step.
        if reason := _reason_against_recompression(video, next_time, end_time):
            return fallback('B', f'Frame {frame} is not a keyframe, and this video {reason}, so it cannot be started '
                            f'exactly in MKV yet: {_early(early, keyframe)}{advice}')
        # MKVToolNix cannot append this join.
        if append_obstacle:
            return fallback('M', f'Frame {frame} is not a keyframe. An exact start in MKV is not available because '
                            f'{append_obstacle}, so {_early(early, keyframe)}')
        # A tool is missing: say how to get it.
        if not encoder or not appender:
            return fallback('D', 'An exact start in MKV needs FFmpeg with the x265 encoder and MKVToolNix. Use Set Up '
                            f'Tools, or choose MP4 or MOV. For now {_early(early, keyframe)}')
        # Safe: a missing next keyframe was already rejected above as 'ends before its next keyframe'.
        count = next_key - wanted
        # Choose re-compression, with the message that explains it.
        result.update(method=RECOMPRESS, frames=count, message=(
            f'Frame {frame} is not a keyframe. The join re-compresses frames {frame} to {frame + count - 1} ({count} '
            'frame(s)) without any loss of quality and copies the rest, so this section starts exactly at frame '
            f'{frame}. Where that cannot be done or checked, for example for frames that carry HDR10+ or caption '
            f'data, it starts at keyframe {first_frame + first_key + 1} instead, and the join says so.'))
        # The re-compression answer.
        return result
    # MKV with H.264: an exact start would need a kind of H.264 that common players decode wrongly.
    if extension == '.mkv' and codec == 'h264':
        return fallback('C', f'Frame {frame} is not a keyframe. An exact H.264 start in MKV would need a kind of '
                        f'H.264 that common players decode wrongly, so {_early(early, keyframe)}{advice}')
    # Everything else: start at the keyframe.
    return fallback('A', _unsupported(frame, early, keyframe))

