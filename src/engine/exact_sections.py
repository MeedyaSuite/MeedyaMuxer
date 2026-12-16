# Put together an MKV section that starts with re-compressed pictures, and check it.
# Copyright © 2026 MWBM Partners. All rights reserved.

# File purpose: build one "exact start" MKV section when a cut must begin on a picture that is not a keyframe, and
# prove it is right. A normal copy can only start at a keyframe (a picture that can be decoded on its own). To start
# earlier, the pictures from the chosen one up to the next keyframe are re-compressed losslessly (src/engine/lossless.py), then
# the source's own pictures are copied from that keyframe on, so every picture is bit-identical to the source.
# How it fits: called from the worker (src/engine/remux_helper.py) as `host`, which supplies tools and packet readers; the plan
# comes from plan_exact_start (docs/plans/exact-starts.md). Tools: FFmpeg https://ffmpeg.org/ffmpeg.html, and mkvmerge
# https://mkvtoolnix.download/doc/mkvmerge.html, mkvpropedit https://mkvtoolnix.download/doc/mkvpropedit.html.
# Entry points: assemble_section() writes the section, verify_section() checks it, measure_join_offsets() measures a join.
"""Parts 4.3.4, 4.3.6 and 4.3.7 of docs/plans/exact-starts.md (#65, D-040, D-047).

A section is the lossless run of pictures from the chosen one to the next keyframe (lossless.py), then the
source's own pictures from that keyframe, then the other tracks from the chosen picture. FFmpeg cuts the copied
parts, MKVToolNix joins the video's pieces, and FFmpeg writes the section. Nothing is trusted: the pictures, packets and times of the finished
section are compared with the source's.

host is the worker module, whose helpers for running tools and reading packets are used here. Times are the
source's own, and the section's time 0 is the chosen picture.
"""
# Counter counts how many packets of each track were used when slicing the joined file. https://docs.python.org/3/library/collections.html
from collections import Counter
# Fraction gives exact times, so there is no floating-point drift. https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# json reads mkvmerge -J output. https://docs.python.org/3/library/json.html
import json
# median_low returns the lower middle value of a list, always an actual member (never an average). https://docs.python.org/3/library/statistics.html
from statistics import median_low

# join_space frees disk space by deleting staged pieces once they are no longer needed.
import join_space
# lossless encodes the re-compressed run and reads and checks the data the pictures carry.
import lossless

# Matroska keeps times to the millisecond.
# 1 ms as an exact fraction: Matroska stores times with millisecond precision by default, so times may differ by this much
# and still be equal. https://www.rfc-editor.org/rfc/rfc9559.html
TOLERANCE = Fraction(1, 1000)


def _picture_step(times):
    """The shortest time between two of these pictures, so that none is mistaken for its neighbour."""
    # Sort the picture times so neighbours are adjacent.
    shown = sorted(times)
    # The smallest positive gap between consecutive times (generator expression), ignoring duplicates (later > earlier).
    return min((later - earlier for earlier, later in zip(shown, shown[1:]) if later > earlier),
               # default is used when there are fewer than two distinct times: 1/25 second (a 25 frames per second picture).
               default=Fraction(1, 25))


def _copy(host, source, output, tracks, filters):
    """Copy some tracks of a file into MKV, keeping their own times except as the filters change them."""
    # Flat list of -map options, two per track: -map 0:<stream index> selects that stream of the first input.
    mapping = [option for track in tracks for option in ('-map', f'0:{track["index"]}')]
    # Run FFmpeg quietly: -nostdin so it never waits on the keyboard, -n so it never overwrites, -copyts to keep the source's own times.
    host.run(host.tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-copyts', '-i', str(source), *mapping, '-c',
             # -c copy copies without re-encoding; -map_chapters -1 drops chapters; -avoid_negative_ts disabled stops FFmpeg shifting times.
             'copy', '-map_chapters', '-1', '-avoid_negative_ts', 'disabled', *filters,
             # Extra options that stop FFmpeg writing stale statistics tags; then the output path.
             *host.stale_statistic_options(tracks), str(output))


# The FFmpeg bitstream filters that cut a track for a section: noise=drop=<expression> removes the packets that are not kept
# (see host.packet_drop_expression), and setts shifts each packet's pts and dts back by `zero` seconds so the section starts at time 0
# (TB is the stream time base). https://ffmpeg.org/ffmpeg-bitstream-filters.html
def _retimed(host, kept, zero):
    # float(zero) is used because FFmpeg expressions take decimal numbers, not fractions. Returns one filter string.
    return f'noise=drop={host.packet_drop_expression(kept)},setts=pts=PTS-({float(zero)})/TB:dts=DTS-({float(zero)})/TB'


def _projection(host, mkvmerge, path, video_number=0):
    """How a Matroska file's video track says the picture is to be projected or turned."""
    # Run mkvmerge -J (JSON identification) and parse its output; take the tracks list, or an empty list when absent.
    tracks = json.loads(host.run(mkvmerge, '-J', str(path))).get('tracks', [])
    # Only the video tracks.
    videos = [track for track in tracks if track.get('type') == 'video']
    # Properties of the wanted video track (video_number counts among the video tracks only); {} if there is no video.
    properties = videos[video_number].get('properties', {}) if videos else {}
    # Keep only the properties whose name starts with projection_ (360 or spherical video and orientation settings).
    return {key: value for key, value in properties.items() if key.startswith('projection_')}


def assemble_section(host, mkvmerge, source, movie, packets, planned, folder, chapters=()):
    """Write folder/<name>.mkv from the plan of plan_exact_start. packets holds every track of the source.

    chapters are the section's chapters, timed from its first picture; they are written in the same pass that writes
    the section, so that no second full copy is made. Returns what verify_section needs. folder must exist; the pieces
    are made in folder/parts, and each is released as soon as the next one has been checked against it (D-141).
    """
    # All streams of the source.
    tracks = movie['streams']
    # The main motion video track (not a cover picture).
    video = next(track for track in tracks if host.is_motion_video(track))
    # Its stream index in the source.
    index = video['index']
    # Every other track, which is copied through unchanged.
    others = [track for track in tracks if track is not video]
    # The plan: times to re-compress (source clock) and the time of the next keyframe.
    times, key_time = planned['recompress'], planned['key_pts']
    # The first chosen picture, which becomes section time 0.
    first = times[0]
    # Scratch folder for the pieces.
    parts = folder / 'parts'
    # Create it (fails if it already exists, which would mean a previous run left pieces).
    parts.mkdir()
    # Keyframe times of the source video.
    keys = sorted(packet['pts'] for packet in packets[index] if packet['key'])
    # The last keyframe at or before the chosen picture; the lossless run is entered there so the decoder has its reference pictures.
    first_key = max((pts for pts in keys if pts <= first), default=keys[0])
    # The smallest gap between pictures from that keyframe to the next one, used to tolerate time rounding.
    step = _picture_step(packet['pts'] for packet in packets[index] if first_key <= packet['pts'] <= key_time)
    # Encode the chosen pictures losslessly into a file in parts/ (see lossless.encode_lossless_run).
    run = lossless.encode_lossless_run(host.tool('ffmpeg'), host.tool('ffprobe'), host.probe, source, video, planned,
                                       parts, step, first_key)

    # The track header, which carries the source's setup data, colour, orientation, language and flags.
    # head.mkv is a track header with no pictures. It carries the source's setup data, colour, orientation, language and flags.
    head = parts / 'head.mkv'
    # Copy zero video frames (-frames:v 0) of the source video track, so only the header is written.
    host.run(host.tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-i', str(source), '-map', f'0:{index}', '-c',
             'copy', '-frames:v', '0', '-map_chapters', '-1', *host.stale_statistic_options([video]), str(head))
    # A Matroska timestamp file for mkvmerge: format v2 lists one time per picture, in milliseconds.
    timestamps = parts / 'run.txt'
    # The first line is the format marker; then each re-compressed picture's time relative to the first, with six decimals.
    timestamps.write_text('# timestamp format v2\n' + ''.join(f'{float((pts - first) * 1000):.6f}\n'
                                                             for pts in times))
    # run.mkv gets the lossless pictures with those exact times.
    pictures = parts / 'run.mkv'
    # mkvmerge -q (quiet) writes run.mkv with the timestamps file applied to track 0.
    host.run(mkvmerge, '-q', '-o', str(pictures), '--timestamps', f'0:{timestamps}', str(run))

    # The source's own pictures from the next keyframe on, which becomes time 0 of this piece.
    # Indexes of the source packets that the copy keeps.
    kept = planned['kept'][index]
    # tail.mkv: the source's own pictures from the next keyframe on.
    tail = parts / 'tail.mkv'
    # Copy with a filter that keeps only those packets and shifts times so the keyframe is time 0 of the piece.
    _copy(host, source, tail, [video], ('-bsf:0', _retimed(host, kept, key_time)))
    # Check the staged copy: its packets must be the source's kept packets.
    host.verify_staged_packets({index: [packets[index][i] for i in kept]}, tail, {index: 0})
    # MKVToolNix writes the last setup data it saw into a keyframe that lacks its own, which here would be the
    # re-compressed pictures'. So every copied keyframe carries the source's (4.3.5).
    # If the copied keyframes lack their own setup data, add it.
    if not host.setup_is_complete(host.setup_coverage(tail, 0)):
        # Remember the plain copy.
        plain = tail
        # add_inband_setup compares its copy with the plain tail before it returns.
        # Write a version with the source's setup data inside each keyframe.
        tail = host.add_inband_setup(plain, parts / 'tail-setup', 0)
        # Delete the plain copy to save disk space (it still exists in the source).
        join_space.release_staged(plain, parts, (source,))

    # video.mkv is the header, the lossless run and the tail joined.
    joined = parts / 'video.mkv'
    # Where the first copied picture should land, relative to the section start.
    wanted = key_time - first
    # No correction is applied on the first attempt.
    shift = None
    # MKVToolNix is told the frame length where the section's pictures are evenly spaced, or it gives HEVC without
    # timing information of its own two frame lengths before each keyframe and at the end (#520).
    length = (None if host.hevc_states_timing(source, index) or video.get('codec_name') != 'hevc'
              else host.even_frame_length([packets[index][i]['pts'] for i in kept] + list(times)))
    timed = () if length is None else ('--default-duration', f'0:{length}ns')
    # MKVToolNix may place the copied pictures a picture late, so their place is measured and corrected once.
    # At most two attempts: the first measures, the second applies the correction.
    for attempt in range(2):
        # Remove an earlier attempt's file.
        joined.unlink(missing_ok=True)
        # The mkvmerge --sync option moves track 0 by `shift` ms; empty on the first attempt.
        sync = () if shift is None else ('--sync', f'0:{shift}')
        # Join head + run + tail: the + sign appends files, in this order.
        host.run(mkvmerge, '-q', '-o', str(joined), *timed, str(head), '+', *timed, str(pictures), '+', *sync, *timed,
                 str(tail))
        # Read the packets of the result.
        written = host.read_clip_packets(joined).get(0, [])
        # Count check: nothing lost or added.
        if len(written) != len(times) + len(kept):
            # Fail the whole section if any picture was lost or added.
            raise ValueError('Putting the section together lost or added pictures.')
        # How far the first copied picture is from where it should be (a Fraction of seconds).
        off = written[len(times)]['pts'] - wanted
        # Within tolerance: done.
        if abs(off) <= TOLERANCE:
            # Leave the loop.
            break
        # Second attempt already failed.
        if attempt:
            # Give up with a message.
            raise ValueError('The copied pictures could not be placed after the re-compressed ones.')
        # Correct by this many milliseconds on the next attempt (rounded to a whole number as mkvmerge wants).
        shift = round(-off * 1000)
    # The section's check compares the copied pictures with the tail's packets, so they are read before it goes.
    # Packet details of the tail, needed later by the check.
    tail_packets = host.read_clip_packets(tail).get(0, [])
    # Delete the tail to save disk space.
    join_space.release_staged(tail, parts, (source,))

    # FFmpeg puts the video and the other tracks into one file, as it writes every other section. MKVToolNix would
    # work out new times for the sound here, a millisecond or two from the source's.
    # The finished section file name follows the source's name.
    output = folder / f'{source.stem}.mkv'
    # Other tracks need copying too.
    if others:
        # others.mkv will hold them.
        rest = parts / 'others.mkv'
        # One bitstream-filter option per other track.
        filters = []
        # Number the tracks as FFmpeg's output order.
        for number, track in enumerate(others):
            # Each track gets the cut-and-shift filter for its kept packets.
            filters.extend((f'-bsf:{number}', _retimed(host, planned['kept'][track['index']], first)))
        # Copy them into others.mkv.
        _copy(host, source, rest, others, filters)
        # The source's order of tracks. Input 0 holds the video, input 1 the others.
        # Input 0 is the joined video; input 1 holds the others; the map follows the source's track order.
        mapping = [option for track in tracks
                   # '0:0' is the joined video, '1:n' the n-th other track.
                   for option in ('-map', '0:0' if track is video else f'1:{others.index(track)}')]
        # Inputs for the final FFmpeg command and the input number that the metadata is taken from ('1').
        inputs, described = ('-i', str(joined), '-copyts', '-i', str(rest)), '1'
    # No other tracks.
    else:
        # Only the video input; metadata comes from input 0.
        mapping, inputs, described = ['-map', '0:0'], ('-i', str(joined)), '0'
    # By default no chapter input; chapter option -1 means none are copied.
    listed, from_input = (), '-1'
    # If chapters were given:
    if chapters:
        # Write them to a small FFmpeg metadata file.
        metadata = parts / 'section-chapters.ffmeta'
        # Chapters are written at the section's own time (starting at 0).
        host.write_chapter_metadata(metadata, [(chapter, Fraction(0)) for chapter in chapters])
        # Add the metadata file as a further input; its number is the count of -i options.
        listed, from_input = ('-f', 'ffmetadata', '-i', str(metadata)), str(inputs.count('-i'))
    # Final pass: FFmpeg writes video and the other tracks into one MKV, copying (no re-encoding).
    host.run(host.tool('ffmpeg'), '-v', 'error', '-nostdin', '-n', '-copyts', *inputs, *listed, *mapping, '-c', 'copy',
             '-map_metadata', described, '-map_chapters', from_input, '-avoid_negative_ts', 'disabled',
             *host.stale_statistic_options(tracks), str(output))
    # The section's check reads the section, the tail's packets and the other tracks, never the joined video.
    # Delete the joined video to save disk space.
    join_space.release_staged(joined, parts, (source,))
    # For MKV sources:
    if source.suffix.lower() == '.mkv':
        # Copy the picture projection and rotation settings across.
        _keep_projection(host, mkvmerge, source, output)
    # What verify_section needs: the output, the folder of pieces, the tail's packets, the others file, and numbers for checking.
    return {'output': output, 'parts': parts, 'tail_packets': tail_packets, 'others': parts / 'others.mkv' if others else None,
            'step': step, 'first_key': first_key}


def _keep_projection(host, mkvmerge, source, output):
    """Copy the source's projection and turn settings to the section where they differ (D-043)."""
    # Source settings, and compare to the section's.
    wanted = _projection(host, mkvmerge, source)
    # The section already has the same settings.
    if wanted == _projection(host, mkvmerge, output):
        # Nothing to do when they already match.
        return
    # Only the pose settings (yaw, pitch, roll) can be edited in place.
    editable = {key: value for key, value in wanted.items() if key.startswith('projection_pose_')}
    # The Matroska tools (mkvpropedit among them), or None.
    tools = host.matroska_chapter_tools()
    # Only edit when there is something editable and the tool exists.
    if editable and tools:
        # Build --set options, with underscores turned into hyphens (mkvpropedit's names).
        settings = [option for key, value in editable.items()
                    for option in ('--set', f'{key.replace("_", "-")}={value}')]
        # mkvpropedit edits the video track's properties in place, without rewriting the file.
        host.run(tools[1], str(output), '--edit', 'track:v1', *settings)
    # Re-read the output's projection settings after the edit to prove it worked.
    if _projection(host, mkvmerge, output) != wanted:
        # Raise when the settings still differ: a section that lost its 360-degree or rotation settings would play wrongly, so it must not be kept silently.
        raise ValueError('The section did not keep how the picture is turned or projected.')


def verify_section(host, source, movie, packets, planned, made):
    """Compare the finished section with the source. Returns the section's packet table."""
    # Every stream of the source file (ffprobe dictionaries).
    tracks = movie['streams']
    # The main motion video track, as in assemble_section.
    video = next(track for track in tracks if host.is_motion_video(track))
    # Its stream index in the source, used to look up packets.
    index = video['index']
    # Re-compressed picture times and the time of the first copied keyframe, both on the source's clock.
    times, key_time = planned['recompress'], planned['key_pts']
    # Section time 0 is this picture, so every section time is source time minus this.
    first = times[0]
    # The section file made by assemble_section.
    output = made['output']
    # Packets read back from the section, keyed by the track's position in it.
    written = host.read_clip_packets(output)
    # Source stream index to position in the section (same order as the source).
    positions = {track['index']: number for number, track in enumerate(tracks)}

    # Pictures: the re-compressed ones at the source's own times, then the copied ones, unchanged.
    # The video packets in the section; an empty list if the position is missing.
    stored = written.get(positions[index], [])
    # The copied pictures' packets as measured on tail.mkv before it was joined.
    tail = made['tail_packets']
    # Counts must agree twice: section pictures equal re-compressed plus copied, and copied equal the planned kept packets.
    if len(stored) != len(times) + len(tail) or len(tail) != len(planned['kept'][index]):
        # Raised when a picture was lost or added during assembly.
        raise ValueError('The section does not hold the planned number of pictures.')
    # Split the section's video packets at the boundary between the re-compressed run and the copied tail.
    run, copied = stored[:len(times)], stored[len(times):]
    # Each re-compressed picture must sit at its planned time (within 1 ms), and the first one must be a keyframe or the section would not start cleanly.
    if any(abs(packet['pts'] - (pts - first)) > TOLERANCE for packet, pts in zip(run, times)) or not run[0]['key']:
        # Raised when the re-compressed pictures drifted.
        raise ValueError('The re-compressed pictures are not at their own times.')
    # Pair each tail packet with the copied packet in the section.
    for before, after in zip(tail, copied):
        # A copied picture must keep the same content hash and the same keyframe flag; a change means a tool altered the data.
        if after['hash'] != before['hash'] or after['key'] != before['key']:
            # Raised for an altered copied picture.
            raise ValueError('A copied picture changed while the section was put together.')
    # Pair each planned kept source packet number with its copied packet.
    for number, after in zip(planned['kept'][index], copied):
        # Times must stay within 2 ms of source time minus section start (twice the Matroska precision, to allow for one rounding each side).
        if abs(after['pts'] - (packets[index][number]['pts'] - first)) > 2 * TOLERANCE:
            # Raised for a copied picture that moved in time.
            raise ValueError('A copied picture moved while the section was put together.')

    # Every copied picture keeps the length the source gives it (#520): a longer one pushes back what follows it.
    for number, after in zip(planned['kept'][index], copied):
        before = packets[index][number]['duration']
        if before and after['duration'] and abs(after['duration'] - before) > 2 * TOLERANCE:
            raise ValueError(f'A copied picture changed its length while the section was put together ({source.name}, '
                             f'picture at {float(packets[index][number]["pts"]):.3f} s).')

    # Other tracks: the source's packets at the same distance from the chosen picture, with the marks that an
    # ordinary cut of them gives.
    # Packets the other tracks should hold: the source's kept packets for each, by source stream index.
    expected = {track['index']: [packets[track['index']][i] for i in planned['kept'][track['index']]]
                for track in tracks if track is not video}
    # Each other track must hold exactly the planned number of packets.
    if any(len(written.get(positions[number], [])) != len(chosen) for number, chosen in expected.items()):
        # Raised when sound or text packets were lost or added.
        raise ValueError('The section does not hold the planned sound and text.')
    # Only tracks that have at least one packet can be compared.
    held = {number: chosen for number, chosen in expected.items() if chosen}
    # Skip this block when no other track has packets.
    if held:
        # Check packet data: host.verify_staged_packets compares each section packet's hash with the source's.
        host.verify_staged_packets(held, output, positions, written,
                                   sound={track['index'] for track in tracks if track['codec_type'] == 'audio'})
        # Read the packets of the plain FFmpeg cut (others.mkv), the reference for start-up packet marks.
        cut = host.read_clip_packets(made['others'])
        # Track number and kept packets, with its slot in the plain cut (slots follow expected's order).
        for place, (number, chosen) in enumerate(expected.items()):
            # Walk the source packet, the plain-cut packet and the section packet for that track together.
            for before, plain, after in zip(chosen, cut.get(place, []), written.get(positions[number], [])):
                # Within the 2 ms allowed for any cut: a start-up packet is placed by the file's one delay setting.
                # Times may differ by 2 ms from the source's, as for any cut.
                if abs(after['pts'] - (before['pts'] - first)) > 2 * TOLERANCE:
                    # Raised with the 1-based track number, so a user can find it.
                    raise ValueError(f'The sound or text of track {number + 1} moved while the section was put '
                                     'together.')
                # The start-up and end settings must match. They are compared with different references on purpose (D8 in the
                # #440 triage): the start-up (skip) value is set by the cut, so the plain cut is the right comparison, while the
                # end padding comes from the source packet, which the section keeps.
                if (after['skip'], after['padding']) != (plain['skip'], before['padding']):
                    # Raised when a start-up or end setting changed.
                    raise ValueError(f'The start-up or end setting of track {number + 1} changed in the section.')

    # Decode both sides and compare picture content; see _check_pictures.
    _check_pictures(host, source, video, packets[index], planned, made)
    # Check that the extra data each re-compressed picture carries is the source's; see _check_metadata.
    _check_metadata(host, source, video, planned, made, positions[index])
    # The caller keeps the packet table for later checks.
    return written


def _check_pictures(host, source, video, table, planned, made):
    """Decode the section up to the keyframe after the first copied one, and compare every picture."""
    # Plan values and the step size (smallest gap between pictures) that assemble_section measured.
    times, key_time, step = planned['recompress'], planned['key_pts'], made['step']
    # Section time 0 on the source's clock.
    first = times[0]
    # The latest time among the copied pictures that are kept.
    last = max(table[i]['pts'] for i in planned['kept'][video['index']])
    # Times of keyframes after the first copied picture, up to the last kept one.
    later = [packet['pts'] for packet in table if packet['key'] and key_time < packet['pts'] <= last]
    # The decode stops at the next keyframe, or one step after the last picture when there is none.
    stop = min(later) if later else last + step
    # Times of every picture shown from the chosen one up to the stop point, in order.
    shown = sorted(packet['pts'] for packet in table if first <= packet['pts'] < stop)
    # The source is entered one keyframe earlier than for the encode, so that an entry that goes wrong in one
    # reading is not repeated in the other.
    # Keyframes before the one the encode entered at; the check enters the source one keyframe earlier so a bad entry is not repeated.
    earlier = [packet['pts'] for packet in table if packet['key'] and packet['pts'] < made['first_key']]
    # The file's start time as an exact fraction; missing or zero is 0.
    start = Fraction(host.probe(source)['format'].get('start_time') or 0)
    # Seek a quarter picture before that keyframe (and never below 0); None means start from the beginning.
    seek = max(max(earlier) - start - step / 4, Fraction(0)) if earlier else None
    # The FFmpeg path and the video's pixel format (the hashes depend on it).
    ffmpeg, pixels = host.tool('ffmpeg'), video['pix_fmt']
    # The arguments both reads share.
    arguments = (ffmpeg, source, video['index'], pixels, shown, stop)
    # First read with the seek.
    try:
        # Hashes of the source's decoded pictures, as a list.
        wanted = lossless.reference_hashes(*arguments, seek, step)
    # The seek can fail where entering the stream is unreliable.
    except ValueError:
        # Try again from the start, with no seek; this is slower but exact.
        wanted = lossless.reference_hashes(*arguments, None, step)
    # Decode the section's first video and write one MD5 per picture (framemd5); -fps_mode passthrough keeps every picture and -enc_time_base:v demux keeps the times.
    listing = host.run(ffmpeg, '-nostdin', '-v', 'error', '-noautorotate', '-i', str(made['output']), '-map',
                       '0:V:0', '-frames:v', str(len(shown)), '-fps_mode', 'passthrough', '-pix_fmt', pixels,
                       '-enc_time_base:v', 'demux', '-f', 'framemd5', '-')
    # Parse the framemd5 output into (time, hash) pairs.
    found = lossless.picture_hashes(listing)
    # The hash sequences must be identical, picture for picture.
    if [digest for _, digest in found] != wanted:
        # Raised when any picture differs from the source.
        raise ValueError('The pictures of the section are not identical to the source.')
    # Where the section starts is checked on the packets (verify_section). FFmpeg may move every time by the same
    # amount, as it does where sound is kept from before the first picture, so the times are compared as steps.
    # The times must match as steps: all moved by the same amount counts as equal.
    if any(abs((time - found[0][0]) - (pts - shown[0])) > TOLERANCE for (time, _), pts in zip(found, shown)):
        # Raised when pictures are at different spacing from the source.
        raise ValueError('The pictures of the section are not at their own times.')


def _check_metadata(host, source, video, planned, made, position):
    """The data each re-compressed picture carries must be the source's, read again from the source (4.3.3)."""
    # Re-compressed picture times and the first copied keyframe's time.
    times, key_time = planned['recompress'], planned['key_pts']
    # Read, from the source, the data each re-compressed picture carries (such as HDR side data), using the same entry point as the encode.
    found = lossless.read_source(host.tool('ffprobe'), source, video['index'], times, key_time, made['first_key'],
                                 made['step'])
    # Data the section cannot carry means the section would not match the source.
    if found['refused']:
        # List what was found, sorted so the message is stable.
        raise ValueError('The section carries data that cannot be copied: ' + ', '.join(sorted(found['refused'])))
    # The data signatures the section actually holds for those pictures.
    stored = lossless.stored_signatures(host.tool('ffprobe'), made['output'], position, len(times))
    # They must equal what the source says they should be.
    if stored != lossless.expected_signatures(found):
        # Raised when the carried data is not the source's.
        raise ValueError('The data the re-compressed pictures carry is not the source\'s.')


def measure_join_offsets(host, parts, output, movies):
    """How far, in milliseconds, MKVToolNix put each part's pictures from its sound in the joined file (4.3.6).

    A part without another track to measure against gives 0.
    """
    # The first part's streams; all parts share the layout.
    streams = movies[0]['streams']
    # Joined file: stream index to slot (its position in the probed list).
    slots = {track['index']: slot for slot, track in enumerate(host.probe(output)['streams'])}
    # Packet times of the joined file by slot; filled by the scanner callback below.
    joined = {}
    # Scan every packet of the joined file; setdefault starts an empty list the first time a slot is seen, then the time is stored as an exact Fraction.
    host.scan_join_packets(output, lambda index, packet: joined.setdefault(slots[index], []).append(
        Fraction(packet['pts_time'])))
    # used counts how many joined packets earlier parts consumed, per slot; offsets collects one value per part.
    used, offsets = Counter(), []
    # Handle each part with its own ffprobe description.
    for part, movie in zip(parts, movies):
        # This part's stream index to slot.
        places = {track['index']: slot for slot, track in enumerate(movie['streams'])}
        # Packet times of this part by slot.
        held = {}
        # Scan this part's packets the same way.
        host.scan_source_packets(part, lambda index, packet: held.setdefault(places[index], []).append(
            Fraction(packet['pts_time'])), hashed=False)
        # slot to the typical shift of that track.
        moved = {}
        # Each slot of this part.
        for slot, times in held.items():
            # The joined file's packets for this part are the next len(times) after those already used for this slot.
            found = joined.get(slot, [])[used[slot]:used[slot] + len(times)]
            # Move the cursor on for the next part.
            used[slot] += len(times)
            # Joining must not lose packets.
            if len(found) != len(times):
                # Raised when it did.
                raise ValueError('Joining lost source packets.')
            # The median shift (joined time minus source time), which ignores a few odd packets.
            moved[slot] = median_low([after - before for before, after in zip(times, found)])
        # This part's video slot.
        video = next(slot for slot in moved if streams[slot]['codec_type'] == 'video')
        # Sound where there is any, since it is what the pictures must stay with.
        # Compare video with sound where there is any, since pictures must stay with the sound.
        against = ([value for slot, value in moved.items() if streams[slot]['codec_type'] == 'audio']
                   or [value for slot, value in moved.items() if slot != video])
        # Offset in whole milliseconds: video shift minus the typical other shift; 0 when there is nothing to compare with.
        offsets.append(round((moved[video] - median_low(against)) * 1000) if against else 0)
    # One value per part, in order.
    return offsets
