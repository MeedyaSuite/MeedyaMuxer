# Put together an MKV section that starts with re-compressed pictures, and check it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Parts 4.3.4, 4.3.6 and 4.3.7 of docs/plans/exact-starts.md (#65, D-040, D-047).

A section is the lossless run of pictures from the chosen one to the next keyframe (lossless.py), then the
source's own pictures from that keyframe, then the other tracks from the chosen picture. FFmpeg cuts the copied
parts, MKVToolNix joins the video's pieces, and FFmpeg writes the section. Nothing is trusted: the pictures, packets and times of the finished
section are compared with the source's.

host is the worker module, whose helpers for running tools and reading packets are used here. Times are the
source's own, and the section's time 0 is the chosen picture.
"""
from collections import Counter
from fractions import Fraction
import json
from statistics import median_low

import join_space
import lossless

# Matroska keeps times to the millisecond.
TOLERANCE = Fraction(1, 1000)


def _picture_step(times):
    """The shortest time between two of these pictures, so that none is mistaken for its neighbour."""
    shown = sorted(times)
    return min((later - earlier for earlier, later in zip(shown, shown[1:]) if later > earlier),
               default=Fraction(1, 25))


def _copy(host, source, output, tracks, filters):
    """Copy some tracks of a file into MKV, keeping their own times except as the filters change them."""
    mapping = [option for track in tracks for option in ('-map', f'0:{track["index"]}')]
    host.run(host.tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-copyts', '-i', str(source), *mapping, '-c',
             'copy', '-map_chapters', '-1', '-avoid_negative_ts', 'disabled', *filters,
             *host.stale_statistic_options(tracks), str(output))


def _retimed(host, kept, zero):
    return f'noise=drop={host.packet_drop_expression(kept)},setts=pts=PTS-({float(zero)})/TB:dts=DTS-({float(zero)})/TB'


def _projection(host, mkvmerge, path, video_number=0):
    """How a Matroska file's video track says the picture is to be projected or turned."""
    tracks = json.loads(host.run(mkvmerge, '-J', str(path))).get('tracks', [])
    videos = [track for track in tracks if track.get('type') == 'video']
    properties = videos[video_number].get('properties', {}) if videos else {}
    return {key: value for key, value in properties.items() if key.startswith('projection_')}


def assemble_section(host, mkvmerge, source, movie, packets, planned, folder, chapters=()):
    """Write folder/<name>.mkv from the plan of plan_exact_start. packets holds every track of the source.

    chapters are the section's chapters, timed from its first picture; they are written in the same pass that writes
    the section, so that no second full copy is made. Returns what verify_section needs. folder must exist; the pieces
    are made in folder/parts, and each is released as soon as the next one has been checked against it (D-141).
    """
    tracks = movie['streams']
    video = next(track for track in tracks if host.is_motion_video(track))
    index = video['index']
    others = [track for track in tracks if track is not video]
    times, key_time = planned['recompress'], planned['key_pts']
    first = times[0]
    parts = folder / 'parts'
    parts.mkdir()
    keys = sorted(packet['pts'] for packet in packets[index] if packet['key'])
    first_key = max((pts for pts in keys if pts <= first), default=keys[0])
    step = _picture_step(packet['pts'] for packet in packets[index] if first_key <= packet['pts'] <= key_time)
    run = lossless.encode_lossless_run(host.tool('ffmpeg'), host.tool('ffprobe'), host.probe, source, video, planned,
                                       parts, step, first_key)

    # The track header, which carries the source's setup data, colour, orientation, language and flags.
    head = parts / 'head.mkv'
    host.run(host.tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-i', str(source), '-map', f'0:{index}', '-c',
             'copy', '-frames:v', '0', '-map_chapters', '-1', *host.stale_statistic_options([video]), str(head))
    timestamps = parts / 'run.txt'
    timestamps.write_text('# timestamp format v2\n' + ''.join(f'{float((pts - first) * 1000):.6f}\n'
                                                             for pts in times))
    pictures = parts / 'run.mkv'
    host.run(mkvmerge, '-q', '-o', str(pictures), '--timestamps', f'0:{timestamps}', str(run))

    # The source's own pictures from the next keyframe on, which becomes time 0 of this piece.
    kept = planned['kept'][index]
    tail = parts / 'tail.mkv'
    _copy(host, source, tail, [video], ('-bsf:0', _retimed(host, kept, key_time)))
    host.verify_staged_packets({index: [packets[index][i] for i in kept]}, tail, {index: 0})
    # MKVToolNix writes the last setup data it saw into a keyframe that lacks its own, which here would be the
    # re-compressed pictures'. So every copied keyframe carries the source's (4.3.5).
    if not host.setup_is_complete(host.setup_coverage(tail, 0)):
        plain = tail
        # add_inband_setup compares its copy with the plain tail before it returns.
        tail = host.add_inband_setup(plain, parts / 'tail-setup', 0)
        join_space.release_staged(plain, parts, (source,))

    joined = parts / 'video.mkv'
    wanted = key_time - first
    shift = None
    # MKVToolNix may place the copied pictures a picture late, so their place is measured and corrected once.
    for attempt in range(2):
        joined.unlink(missing_ok=True)
        sync = () if shift is None else ('--sync', f'0:{shift}')
        host.run(mkvmerge, '-q', '-o', str(joined), str(head), '+', str(pictures), '+', *sync, str(tail))
        written = host.read_clip_packets(joined).get(0, [])
        if len(written) != len(times) + len(kept):
            raise ValueError('Putting the section together lost or added pictures.')
        off = written[len(times)]['pts'] - wanted
        if abs(off) <= TOLERANCE:
            break
        if attempt:
            raise ValueError('The copied pictures could not be placed after the re-compressed ones.')
        shift = round(-off * 1000)
    # The section's check compares the copied pictures with the tail's packets, so they are read before it goes.
    tail_packets = host.read_clip_packets(tail).get(0, [])
    join_space.release_staged(tail, parts, (source,))

    # FFmpeg puts the video and the other tracks into one file, as it writes every other section. MKVToolNix would
    # work out new times for the sound here, a millisecond or two from the source's.
    output = folder / f'{source.stem}.mkv'
    if others:
        rest = parts / 'others.mkv'
        filters = []
        for number, track in enumerate(others):
            filters.extend((f'-bsf:{number}', _retimed(host, planned['kept'][track['index']], first)))
        _copy(host, source, rest, others, filters)
        # The source's order of tracks. Input 0 holds the video, input 1 the others.
        mapping = [option for track in tracks
                   for option in ('-map', '0:0' if track is video else f'1:{others.index(track)}')]
        inputs, described = ('-i', str(joined), '-copyts', '-i', str(rest)), '1'
    else:
        mapping, inputs, described = ['-map', '0:0'], ('-i', str(joined)), '0'
    listed, from_input = (), '-1'
    if chapters:
        metadata = parts / 'section-chapters.ffmeta'
        host.write_chapter_metadata(metadata, [(chapter, Fraction(0)) for chapter in chapters])
        listed, from_input = ('-f', 'ffmetadata', '-i', str(metadata)), str(inputs.count('-i'))
    host.run(host.tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-copyts', *inputs, *listed, *mapping, '-c', 'copy',
             '-map_metadata', described, '-map_chapters', from_input, '-avoid_negative_ts', 'disabled',
             *host.stale_statistic_options(tracks), str(output))
    # The section's check reads the section, the tail's packets and the other tracks, never the joined video.
    join_space.release_staged(joined, parts, (source,))
    if source.suffix.lower() == '.mkv':
        _keep_projection(host, mkvmerge, source, output)
    return {'output': output, 'parts': parts, 'tail_packets': tail_packets, 'others': parts / 'others.mkv' if others else None,
            'step': step, 'first_key': first_key}


def _keep_projection(host, mkvmerge, source, output):
    """Copy the source's projection and turn settings to the section where they differ (D-043)."""
    wanted = _projection(host, mkvmerge, source)
    if wanted == _projection(host, mkvmerge, output):
        return
    editable = {key: value for key, value in wanted.items() if key.startswith('projection_pose_')}
    tools = host.matroska_chapter_tools()
    if editable and tools:
        settings = [option for key, value in editable.items()
                    for option in ('--set', f'{key.replace("_", "-")}={value}')]
        host.run(tools[1], str(output), '--edit', 'track:v1', *settings)
    if _projection(host, mkvmerge, output) != wanted:
        raise ValueError('The section did not keep how the picture is turned or projected.')


def verify_section(host, source, movie, packets, planned, made):
    """Compare the finished section with the source. Returns the section's packet table."""
    tracks = movie['streams']
    video = next(track for track in tracks if host.is_motion_video(track))
    index = video['index']
    times, key_time = planned['recompress'], planned['key_pts']
    first = times[0]
    output = made['output']
    written = host.read_clip_packets(output)
    positions = {track['index']: number for number, track in enumerate(tracks)}

    # Pictures: the re-compressed ones at the source's own times, then the copied ones, unchanged.
    stored = written.get(positions[index], [])
    tail = made['tail_packets']
    if len(stored) != len(times) + len(tail) or len(tail) != len(planned['kept'][index]):
        raise ValueError('The section does not hold the planned number of pictures.')
    run, copied = stored[:len(times)], stored[len(times):]
    if any(abs(packet['pts'] - (pts - first)) > TOLERANCE for packet, pts in zip(run, times)) or not run[0]['key']:
        raise ValueError('The re-compressed pictures are not at their own times.')
    for before, after in zip(tail, copied):
        if after['hash'] != before['hash'] or after['key'] != before['key']:
            raise ValueError('A copied picture changed while the section was put together.')
    for number, after in zip(planned['kept'][index], copied):
        if abs(after['pts'] - (packets[index][number]['pts'] - first)) > 2 * TOLERANCE:
            raise ValueError('A copied picture moved while the section was put together.')

    # Other tracks: the source's packets at the same distance from the chosen picture, with the marks that an
    # ordinary cut of them gives.
    expected = {track['index']: [packets[track['index']][i] for i in planned['kept'][track['index']]]
                for track in tracks if track is not video}
    if any(len(written.get(positions[number], [])) != len(chosen) for number, chosen in expected.items()):
        raise ValueError('The section does not hold the planned sound and text.')
    held = {number: chosen for number, chosen in expected.items() if chosen}
    if held:
        host.verify_staged_packets(held, output, positions, written)
        cut = host.read_clip_packets(made['others'])
        for place, (number, chosen) in enumerate(expected.items()):
            for before, plain, after in zip(chosen, cut.get(place, []), written.get(positions[number], [])):
                # Within the 2 ms allowed for any cut: a start-up packet is placed by the file's one delay setting.
                if abs(after['pts'] - (before['pts'] - first)) > 2 * TOLERANCE:
                    raise ValueError(f'The sound or text of track {number + 1} moved while the section was put '
                                     'together.')
                if (after['skip'], after['padding']) != (plain['skip'], before['padding']):
                    raise ValueError(f'The start-up or end setting of track {number + 1} changed in the section.')

    _check_pictures(host, source, video, packets[index], planned, made)
    _check_metadata(host, source, video, planned, made, positions[index])
    return written


def _check_pictures(host, source, video, table, planned, made):
    """Decode the section up to the keyframe after the first copied one, and compare every picture."""
    times, key_time, step = planned['recompress'], planned['key_pts'], made['step']
    first = times[0]
    last = max(table[i]['pts'] for i in planned['kept'][video['index']])
    later = [packet['pts'] for packet in table if packet['key'] and key_time < packet['pts'] <= last]
    stop = min(later) if later else last + step
    shown = sorted(packet['pts'] for packet in table if first <= packet['pts'] < stop)
    # The source is entered one keyframe earlier than for the encode, so that an entry that goes wrong in one
    # reading is not repeated in the other.
    earlier = [packet['pts'] for packet in table if packet['key'] and packet['pts'] < made['first_key']]
    start = Fraction(host.probe(source)['format'].get('start_time') or 0)
    seek = max(max(earlier) - start - step / 4, Fraction(0)) if earlier else None
    ffmpeg, pixels = host.tool('ffmpeg'), video['pix_fmt']
    arguments = (ffmpeg, source, video['index'], pixels, shown, stop)
    try:
        wanted = lossless.reference_hashes(*arguments, seek, step)
    except ValueError:
        wanted = lossless.reference_hashes(*arguments, None, step)
    listing = host.run(ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-i', str(made['output']), '-map',
                       '0:V:0', '-frames:v', str(len(shown)), '-fps_mode', 'passthrough', '-pix_fmt', pixels,
                       '-enc_time_base:v', 'demux', '-f', 'framemd5', '-')
    found = lossless.picture_hashes(listing)
    if [digest for _, digest in found] != wanted:
        raise ValueError('The pictures of the section are not identical to the source.')
    # Where the section starts is checked on the packets (verify_section). FFmpeg may move every time by the same
    # amount, as it does where sound is kept from before the first picture, so the times are compared as steps.
    if any(abs((time - found[0][0]) - (pts - shown[0])) > TOLERANCE for (time, _), pts in zip(found, shown)):
        raise ValueError('The pictures of the section are not at their own times.')


def _check_metadata(host, source, video, planned, made, position):
    """The data each re-compressed picture carries must be the source's, read again from the source (4.3.3)."""
    times, key_time = planned['recompress'], planned['key_pts']
    found = lossless.read_source(host.tool('ffprobe'), source, video['index'], times, key_time, made['first_key'],
                                 made['step'])
    if found['refused']:
        raise ValueError('The section carries data that cannot be copied: ' + ', '.join(sorted(found['refused'])))
    stored = lossless.stored_signatures(host.tool('ffprobe'), made['output'], position, len(times))
    if stored != lossless.expected_signatures(found):
        raise ValueError('The data the re-compressed pictures carry is not the source\'s.')


def measure_join_offsets(host, parts, output, movies):
    """How far, in milliseconds, MKVToolNix put each part's pictures from its sound in the joined file (4.3.6).

    A part without another track to measure against gives 0.
    """
    streams = movies[0]['streams']
    slots = {track['index']: slot for slot, track in enumerate(host.probe(output)['streams'])}
    joined = {}
    host.scan_join_packets(output, lambda index, packet: joined.setdefault(slots[index], []).append(
        Fraction(packet['pts_time'])))
    used, offsets = Counter(), []
    for part, movie in zip(parts, movies):
        places = {track['index']: slot for slot, track in enumerate(movie['streams'])}
        held = {}
        host.scan_join_packets(part, lambda index, packet: held.setdefault(places[index], []).append(
            Fraction(packet['pts_time'])))
        moved = {}
        for slot, times in held.items():
            found = joined.get(slot, [])[used[slot]:used[slot] + len(times)]
            used[slot] += len(times)
            if len(found) != len(times):
                raise ValueError('Joining lost source packets.')
            moved[slot] = median_low([after - before for before, after in zip(times, found)])
        video = next(slot for slot in moved if streams[slot]['codec_type'] == 'video')
        # Sound where there is any, since it is what the pictures must stay with.
        against = ([value for slot, value in moved.items() if streams[slot]['codec_type'] == 'audio']
                   or [value for slot, value in moved.items() if slot != video])
        offsets.append(round((moved[video] - median_low(against)) * 1000) if against else 0)
    return offsets
