# Reads the crop and picture-area signals a video file already carries: MKV PixelCrop, MP4 clap, AFD and Dolby Vision Level 5 (#618, D-462).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 3 of build 91: reading signals, never writing them.

What this module does: it finds the picture-area signals a video already holds and turns each into a run of the shared display
section (spec 13.6, `display_section`): the whole-film MKV `PixelCrop*` and MP4 `clap` (read from the container), the AFD code of
H.264 and HEVC pictures (read from SEI messages without decoding), and the Dolby Vision Level 5 active area (read with the
`dovi_tool` program). Each run names where it came from and is never confirmed (a person confirms detections, not signals).

What it does NOT do: it writes nothing into the video or into a sidecar (the caller merges the runs with `display_section.merge`),
and it never decodes pictures. Every number read from a file or a tool is range-checked first (D-257). AFD is read from the public
ATSC A/53 Part 4 and SMPTE ST 2016-1 layout (D-117).
"""
# bisect: finds the first picture time after a run. https://docs.python.org/3/library/bisect.html
import bisect
# json: dovi_tool's report is JSON. https://docs.python.org/3/library/json.html
import json
# math: floor of a crop amount, so a crop is never larger than the file says. https://docs.python.org/3/library/math.html
import math
# os: finds the helper programs. https://docs.python.org/3/library/os.html
import os
# subprocess runs ffmpeg, ffprobe and dovi_tool with argument lists and no shell. https://docs.python.org/3/library/subprocess.html
import subprocess
# tempfile: the private folder dovi_tool writes into. https://docs.python.org/3/library/tempfile.html
import tempfile
# Fraction: exact arithmetic for clap fractions and sample aspect ratios. https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# Path: file names. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

import display_section

# The codecs whose pictures carry AFD in SEI messages: NAL unit types to keep (access-unit delimiter, SEI types) and the NAL header size.
CODECS = {'h264': {'aud': 9, 'sei': (6,), 'header': 1}, 'hevc': {'aud': 35, 'sei': (39, 40), 'header': 2}}
# The environment variable that can name the dovi_tool program (the same one the HDR code uses).
DOVI_ENVIRONMENT = 'MEEDYA_DOVI_TOOL'
# Folders searched for dovi_tool after the bundled copy.
DOVI_DIRECTORIES = ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin')
# How many pictures a sampled read looks at from the start, and in each later window.
SAMPLE_FIRST = 2000
SAMPLE_WINDOW = 500
# Where the later sampled windows start, as a share of the file's length.
SAMPLE_SHARES = (Fraction(1, 4), Fraction(1, 2), Fraction(3, 4))
# The words for AFD codes 0 to 15 (ETSI TS 101 154 Annex B, ATSC A/53 Part 4). Codes not named are reserved.
AFD_WORDS = {0: 'not stated', 2: '16:9 picture at the top', 3: '14:9 picture at the top', 4: 'picture wider than 16:9, centred',
             8: 'the whole frame', 9: '4:3 picture centred', 10: '16:9 picture centred', 11: '14:9 picture centred',
             13: '4:3 picture with 14:9 protection', 14: '16:9 picture with 14:9 protection', 15: '16:9 picture with 4:3 protection'}
# The most pictures one scan reads, a guard for a hostile file.
MAX_PICTURES = 50_000_000


def _ns(text):
    """Whole nanoseconds from a decimal seconds text such as '95.125000', or None when it is missing, not a number or negative."""
    # ffprobe writes N/A for an unknown time.
    try:
        # Split at the point without going through a float.
        whole, _, fraction = str(text).strip().partition('.')
        # Digits only.
        if not whole.isdigit() or (fraction and not fraction.isdigit()):
            # Not a time.
            return None
        # Nine digits of fraction.
        value = int(whole) * 1_000_000_000 + int((fraction + '000000000')[:9] or 0)
    # Anything odd.
    except (TypeError, ValueError):
        # Unknown.
        return None
    # Bounded by the section's own limit.
    return value if value <= display_section.MAX_TIME else None


def _main_video(movie):
    """The first real video stream (not cover art) of an FFprobe result, or None."""
    # Each stream.
    for stream in movie.get('streams', []):
        # Real video only.
        if stream.get('codec_type') == 'video' and not (stream.get('disposition') or {}).get('attached_pic'):
            # The main one.
            return stream
    # None.
    return None


def _duration_ns(movie):
    """The file's duration in whole nanoseconds, or None."""
    # Imported here with the sidecar code.
    import meedyameta_sidecar
    # The shared reader of that number.
    return meedyameta_sidecar.duration_ns(movie)


def find_dovi_tool(tools):
    """The path of the dovi_tool program: the tools mapping, the environment override, the bundled copy, then the usual folders. None if absent."""
    # Candidates in priority order.
    candidates = [tools.get('dovi_tool') if isinstance(tools, dict) else None, os.environ.get(DOVI_ENVIRONMENT),
                  Path(__file__).resolve().parent.parent / 'MacOS' / 'dovi_tool']
    # The usual folders and PATH.
    candidates += [Path(folder) / 'dovi_tool' for folder in dict.fromkeys((*DOVI_DIRECTORIES, *os.get_exec_path()))]
    # The first runnable file.
    for candidate in candidates:
        # Skip empty names and anything that is not a runnable file.
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            # Found.
            return str(candidate)
    # Not installed.
    return None


# ----------------------------------------------------------------------------------------------- container signals
def _crop_run(source, crop, stored, duration, notes, label):
    """A whole-film run for a container crop, or None (with a plain note) when the crop breaks the picture rules (D-133)."""
    # The same rule the section's reader applies.
    why = display_section._check_crop(crop, stored[0], stored[1])
    # Wrong.
    if why:
        # A note, not a run.
        notes.append(f'{label}: {why}, so it was not used')
        # No run.
        return None
    # Nothing is cut: no run.
    if not any(crop.values()):
        # Nothing to say.
        return None
    # Needs a length to cover.
    if not duration:
        # Say why.
        notes.append(f'{label}: the length of the file is not known, so it was not used')
        # No run.
        return None
    # The run covers the whole film.
    return {'start': 0, 'end': duration, 'crop': dict(crop), 'source': source, 'confirmed': False, 'confidence': 100}


def _mkv_signals(path, stored, duration, notes):
    """The whole-film PixelCrop of the first video track of a Matroska file as a list of runs."""
    # Imported here: only a Matroska file needs the reader.
    import matroska_details as mkv
    # Read the tracks.
    document = mkv.read(path)
    # The first video track (TrackType 1).
    track = next((t for t in mkv.tracks(document) if mkv.get(t, 'TrackType') == 1), None)
    # No video.
    if track is None:
        # Nothing.
        return []
    # Its video settings.
    video = mkv.get(track, 'Video') or []
    # The four sides, each a whole number from 0.
    crop = {side: mkv.get(video, name, 0) for side, name in (('left', 'PixelCropLeft'), ('top', 'PixelCropTop'),
                                                             ('right', 'PixelCropRight'), ('bottom', 'PixelCropBottom'))}
    # Only whole, non-negative numbers are used.
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in crop.values()):
        # A note.
        notes.append('Picture area (MKV crop): a crop value is not a whole number, so it was not used')
        # No run.
        return []
    # The stored size the crop is relative to.
    size = (mkv.get(video, 'PixelWidth'), mkv.get(video, 'PixelHeight'))
    # It must match what the section will record.
    if size != tuple(stored):
        # The file's own size is not the one the section records.
        notes.append('Picture area (MKV crop): the stored picture size differs from the one read elsewhere, so it was not used')
        # No run.
        return []
    # The run.
    run = _crop_run('mkv-pixelcrop', crop, stored, duration, notes, 'Picture area (MKV crop)')
    # As a list.
    return [run] if run else []


def _mp4_signals(path, stored, duration, notes):
    """The whole-film clean aperture (`clap`) of the first video track of an MP4 or MOV file as a list of runs."""
    # Imported here with the other MP4 readers.
    import properties_ours as ours
    # The video tracks' picture descriptions.
    tracks = ours.mp4_stereo_tracks(path)
    # The first video track (lowest id).
    first = tracks[min(tracks)] if tracks else None
    # No video track.
    if not first or not first['entries']:
        # Nothing.
        return []
    # The crop boxes of its picture descriptions.
    boxes = [entry.get('crop_box') for entry in first['entries']]
    # None says nothing.
    if not any(boxes):
        # Nothing.
        return []
    # One description is one picture: several that differ cannot be a whole-film crop (FFmpeg would apply one to every picture).
    if any(box != boxes[0] for box in boxes) or not boxes[0]:
        # Say so.
        notes.append('Picture area (MP4 clean aperture): the picture descriptions differ, so it was not used')
        # No run.
        return []
    # The size the description records must be the one the section will record.
    if first['entries'][0].get('size') != tuple(stored):
        # A note.
        notes.append('Picture area (MP4 clean aperture): the stored picture size differs from the one read elsewhere, so it was not used')
        # No run.
        return []
    # The run.
    run = _crop_run('mp4-clap', boxes[0], stored, duration, notes, 'Picture area (MP4 clean aperture)')
    # As a list.
    return [run] if run else []


def container_signals(path, movie):
    """The whole-film crop the container states, as (runs, notes).

    A Matroska file gives its `PixelCrop*` of the first video track (source `mkv-pixelcrop`); an MP4 or MOV gives its `clap` (source
    `mp4-clap`; the crop is rounded inward so it is never larger than the box says). A crop that breaks the half-picture rule (D-133)
    is a note, not a run. Never raises: an unreadable file gives no runs and a note."""
    # Notes, in plain English.
    notes = []
    # The stored size and length.
    stream = _main_video(movie)
    # No video.
    if stream is None:
        # Nothing to read.
        return [], notes
    # The size the section would record.
    stored = display_section.stored_size(movie)
    # Needs a size.
    if stored is None:
        # Nothing.
        return [], notes
    # The length of the file.
    duration = _duration_ns(movie)
    # The container by name.
    suffix = Path(path).suffix.lower()
    # Any trouble reading is a note.
    try:
        # Matroska family.
        if suffix in ('.mkv', '.mk3d', '.webm'):
            # Read the track header.
            return _mkv_signals(path, stored, duration, notes), notes
        # QuickTime family.
        if suffix in ('.mp4', '.m4v', '.mov'):
            # Read the sample descriptions.
            return _mp4_signals(path, stored, duration, notes), notes
    # A damaged container.
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        # Say so and carry on.
        notes.append('Picture area (container crop): the file could not be read for it')
    # Other containers hold no whole-film crop.
    return [], notes


# ----------------------------------------------------------------------------------------------- AFD
def _unescape(data):
    """Bytes of a NAL unit payload with the emulation-prevention bytes (00 00 03) removed."""
    # The clean bytes.
    body = bytearray()
    # Zeros in a row.
    zeros = 0
    # Each byte.
    for byte in data:
        # An inserted 03 after two zeros is not data.
        if zeros >= 2 and byte == 3:
            # Forget the zeros.
            zeros = 0
            # Skip it.
            continue
        # Real data.
        body.append(byte)
        # Count zeros in a row.
        zeros = zeros + 1 if byte == 0 else 0
    # The result.
    return bytes(body)


def afd_messages(unit, header):
    """The AFD messages in one SEI NAL unit (header bytes included): (codes, skipped).

    codes: for each message found, the 4-bit code, or None when its active_format_flag is 0. skipped: how many messages that looked like
    AFD (country 0xB5, provider 0x0031, identifier DTG1) were short, long or malformed. Messages of other kinds are ignored. Reads at
    most the unit; never raises."""
    # The data with emulation bytes removed.
    body = _unescape(unit[header:])
    # Codes and the skipped count, and the read position.
    codes, skipped, position = [], 0, 0
    # Walk the messages; the last byte may be the 0x80 stop bit.
    while position < len(body) and not (body[position] == 0x80 and position == len(body) - 1):
        # Type and size are runs of 0xFF plus a last byte.
        kind = size = 0
        # The type.
        while position < len(body) and body[position] == 0xFF:
            # 255 per byte.
            kind += 255
            # Next.
            position += 1
        # Ran out of data.
        if position >= len(body):
            # Stop.
            break
        # Last byte of the type.
        kind += body[position]
        # Next.
        position += 1
        # The size, the same way.
        while position < len(body) and body[position] == 0xFF:
            # 255 per byte.
            size += 255
            # Next.
            position += 1
        # Ran out of data.
        if position >= len(body):
            # Stop.
            break
        # Last byte of the size.
        size += body[position]
        # Next.
        position += 1
        # A message that runs past the unit is damaged.
        if position + size > len(body):
            # Counted only when it was a T.35 message.
            if kind == 4:
                # One skipped.
                skipped += 1
            # Stop reading this unit.
            break
        # The payload.
        payload = body[position:position + size]
        # Past it.
        position += size
        # Only user data registered by ITU-T T.35 (type 4) can be AFD.
        if kind != 4:
            # Another kind of message.
            continue
        # Country USA, provider ATSC, identifier DTG1.
        if len(payload) < 7 or payload[0] != 0xB5 or payload[1:3] != b'\x00\x31' or payload[3:7] != b'DTG1':
            # Not AFD.
            continue
        # afd_data(): reserved 0, active_format_flag, then six more bits.
        data = payload[7:]
        # Empty or a reserved bit set.
        if not data or data[0] & 0x80:
            # Malformed.
            skipped += 1
            # Next message.
            continue
        # The flag.
        if (data[0] >> 6) & 1:
            # With the flag the code follows as 1111 then four bits, in exactly one more byte.
            if len(data) != 2 or data[1] >> 4 != 0xF:
                # Malformed.
                skipped += 1
                # Next message.
                continue
            # The code.
            codes.append(data[1] & 0x0F)
        # Without the flag the data is that single byte.
        elif len(data) == 1:
            # No code: the stream says it has none.
            codes.append(None)
        # Anything else is malformed.
        else:
            # Count it.
            skipped += 1
    # Done.
    return codes, skipped


def _units(pipe):
    """Yields the NAL units of an Annex B stream read from `pipe` (bytes after the start code, trailing zero padding removed)."""
    # Bytes read and not yet cut.
    pending = b''
    # One piece at a time.
    while True:
        # A megabyte.
        piece = pipe.read(1 << 20)
        # The data in hand.
        buffer = pending + piece
        # Where start codes are.
        starts = []
        # Find each 00 00 01.
        at = buffer.find(b'\x00\x00\x01')
        # Loop.
        while at != -1:
            # Remember it.
            starts.append(at)
            # Next.
            at = buffer.find(b'\x00\x00\x01', at + 3)
        # Every unit between two start codes is whole; the last may continue in the next piece.
        for begin, end in zip(starts, starts[1:]):
            # The unit.
            yield buffer[begin + 3:end].rstrip(b'\x00')
        # What is left over.
        pending = buffer[starts[-1]:] if starts else buffer[-2:]
        # The end of the data: the last unit is whole.
        if not piece:
            # Yield it.
            if starts:
                # The final unit.
                yield pending[3:].rstrip(b'\x00')
            # Done.
            return


# The input options that begin a read at `start` seconds. Input: seconds (from the start of the file). Output: ffmpeg arguments. Every
# window read (AFD codes, Level 5, picture times) uses these same options, so all of them cover the very same pictures: ffmpeg with
# stream copy starts at the first key picture at or after the time, which ffprobe's own -read_intervals does not (#620).
def _seek_options(start):
    # -copyts keeps the file's own times, so the times of the pictures match what the full read gives.
    return ['-ss', f'{start:.3f}', '-copyts']


def afd_scan(path, stream, tools, limit=None, start=None):
    """Read the AFD codes of an H.264 or HEVC video track without decoding it.

    path: the file. stream: the FFprobe stream. tools: needs `ffmpeg`. limit: stop after this many pictures (None for all). start: seconds
    to begin at (None for the start; the read then begins at the nearest earlier key picture). Returns (entries, pictures, skipped):
    entries is a list of (picture number from 0 in decode order, code or None) for the pictures that carry a message, pictures is how
    many pictures were read, skipped counts malformed messages. Raises RuntimeError when ffmpeg fails."""
    # The codec's unit numbers.
    spec = CODECS.get(stream.get('codec_name'))
    # Only H.264 and HEVC.
    if spec is None:
        # Nothing to read.
        return [], 0, 0
    # The name of the codec for ffmpeg's filters and raw format.
    codec = stream['codec_name']
    # Keep only access-unit delimiters (one per picture, inserted if missing) and SEI messages.
    keep = '|'.join(str(number) for number in (spec['aud'], *spec['sei']))
    # Copy the track only; no decoding.
    command = [tools['ffmpeg'], '-v', 'error', '-nostdin']
    # A later start.
    if start:
        # Seek before the input, the same way `picture_times` does so the codes and the times cover the same pictures (#620).
        command += _seek_options(start)
    # The rest of the command.
    command += ['-i', str(path), '-map', f'0:{stream["index"]}', '-c', 'copy']
    # A limit counts pictures.
    if limit:
        # Stop after this many.
        command += ['-frames:v', str(limit)]
    # The filters: Annex B, then any delimiters the stream already has are removed and exactly one is put in front of every picture (a
    # stream from broadcast TV has its own, and keeping both would count each picture twice), then only the delimiters and SEI units.
    command += ['-bsf:v', f'{codec}_mp4toannexb,{codec}_metadata=aud=remove,{codec}_metadata=aud=insert,filter_units=pass_types={keep}',
                '-f', codec, '-']
    # What was found.
    entries, skipped, pictures = {}, 0, 0
    # The error text goes to a file so a full pipe never blocks.
    with tempfile.TemporaryFile() as errors:
        # Start ffmpeg with its data on a pipe.
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)
        # Always end the process.
        try:
            # Each unit.
            for unit in _units(process.stdout):
                # Empty units carry nothing.
                if not unit:
                    # Next.
                    continue
                # The unit type.
                kind = (unit[0] & 31) if spec['header'] == 1 else ((unit[0] >> 1) & 63)
                # A new picture.
                if kind == spec['aud']:
                    # Count it.
                    pictures += 1
                    # A guard for a hostile file.
                    if pictures > MAX_PICTURES:
                        # Stop reading.
                        break
                # A message unit.
                elif kind in spec['sei']:
                    # Its AFD messages.
                    codes, bad = afd_messages(unit, spec['header'])
                    # Count the malformed ones.
                    skipped += bad
                    # The last message of a picture wins.
                    for code in codes:
                        # The picture is the last delimiter seen.
                        entries[max(pictures - 1, 0)] = code
        # Always end ffmpeg and read its status.
        finally:
            # Close the pipe: a guard stop leaves ffmpeg running, and closing it ends ffmpeg too.
            process.stdout.close()
            # Wait for it.
            status = process.wait()
        # A failure.
        if status and status != -13:
            # The reason.
            errors.seek(0)
            # Plain message without paths.
            raise RuntimeError('ffmpeg could not read the pictures: ' + errors.read().decode(errors='replace').strip()[:200])
    # In picture order.
    return sorted(entries.items()), pictures, skipped


def _afd_crop(code, stored, sar):
    """The crop box (left, top, right, bottom) an AFD code fixes inside the coded frame, or None when the code fixes no exact shape.

    Codes 9, 10 and 11 name a centred 4:3, 16:9 or 14:9 picture. `sar` is the sample aspect ratio as a Fraction (None for square)."""
    # The shapes with an exact answer.
    target = {9: Fraction(4, 3), 10: Fraction(16, 9), 11: Fraction(14, 9)}.get(code)
    # Others fix none.
    if target is None:
        # No box.
        return None
    # Width and height of the coded frame.
    width, height = stored
    # The frame's own shape.
    shape = Fraction(width) * (sar or 1) / Fraction(height)
    # Cuts on each side.
    left = top = 0
    # A wider frame has bars at the sides.
    if shape > target:
        # The width the picture needs, in stored pixels.
        needed = Fraction(height) * target / (sar or 1)
        # Half of the rest, rounded down so nothing real is cut.
        left = max(0, math.floor((width - needed) / 2))
    # A taller frame has bars above and below.
    elif shape < target:
        # The height the picture needs.
        needed = Fraction(width) * (sar or 1) / target
        # Half of the rest, rounded down.
        top = max(0, math.floor((height - needed) / 2))
    # The box.
    return {'left': left, 'top': top, 'right': left, 'bottom': top}


def _tidy(runs):
    """Runs of one source sorted by start, with every run cut so that it ends where the next of the same source begins; empty runs dropped."""
    # Group by source.
    out = []
    # Each source on its own.
    for source in dict.fromkeys(run['source'] for run in runs):
        # This source's runs in time order.
        mine = sorted((run for run in runs if run['source'] == source), key=lambda run: (run['start'], run['end']))
        # Cut each at the next start.
        for run, after in zip(mine, mine[1:] + [None]):
            # The new end.
            if after is not None and after['start'] < run['end']:
                # Shorter.
                run = dict(run, end=after['start'])
            # Not empty.
            if run['end'] > run['start']:
                # Keep it.
                out.append(run)
    # In time order.
    return sorted(out, key=lambda run: (run['start'], run['end']))


def _span(first, last, times, ordered, end_ns):
    """(start, end) in nanoseconds of the pictures first..last (decode order), or None. The end is the time of the first picture after them."""
    # The known times of those pictures.
    members = [times[i] for i in range(first, last + 1) if i < len(times) and times[i] is not None]
    # None known.
    if not members:
        # No span.
        return None
    # The start and the latest time inside the run.
    begin, top = min(members), max(members)
    # The first picture time after the run.
    at = bisect.bisect_right(ordered, top)
    # Or the end of the data.
    end = ordered[at] if at < len(ordered) else end_ns
    # A usable span.
    return (begin, end) if end is not None and end > begin else None


def afd_runs(codes, frame_times, stored, sar, end_ns=None):
    """Runs from AFD codes. codes: [(picture number, code or None)] as `afd_scan` gives. frame_times: the presentation time of each picture
    in decode order, in nanoseconds (None for an unknown one). stored: (width, height). sar: sample aspect ratio (Fraction or None).
    end_ns: the end of the last run, when it reaches the last picture.

    Pictures that follow each other with the same code make one run; a picture without a message, or with the flag off, ends it. Code 8
    (the whole frame) makes no run. A `crop` is set only for codes 9, 10 and 11 and only when it leaves at least half the picture; other
    codes give a run with `code` and no `crop`."""
    # Times in order, for finding what comes after a run.
    ordered = sorted(t for t in frame_times if t is not None)
    # Group consecutive pictures with the same code.
    groups = []
    # Each message.
    for number, code in codes:
        # A code is needed, and code 8 is the whole frame.
        if code is None or code == 8:
            # Ends any open group.
            groups.append(None)
            # Next.
            continue
        # Same code as the open group and the next picture.
        if groups and groups[-1] and groups[-1][2] == code and groups[-1][1] + 1 == number:
            # Extend it.
            groups[-1][1] = number
        else:
            # Start one.
            groups.append([number, number, code])
    # Build the runs.
    runs = []
    # Each group.
    for group in groups:
        # A break marker.
        if not group:
            # Skip.
            continue
        # Its times.
        span = _span(group[0], group[1], frame_times, ordered, end_ns)
        # No time known.
        if span is None:
            # Skip.
            continue
        # The run.
        run = {'start': span[0], 'end': span[1], 'source': 'afd', 'code': group[2], 'confirmed': False, 'confidence': 100}
        # An exact shape, when the code fixes one and it is sound.
        box = _afd_crop(group[2], stored, sar)
        # Only a crop that passes the picture rules.
        if box is not None and display_section._check_crop(box, stored[0], stored[1]) is None:
            # Put it in, after the times.
            run['crop'] = box
        # Keep it.
        runs.append(run)
    # No overlap inside the source.
    return _tidy(runs)


# ----------------------------------------------------------------------------------------------- Dolby Vision Level 5
def level5_scan(path, stream, dovi_tool, tools, limit=None, start=None):
    """Read the Dolby Vision Level 5 active area of an HEVC video track with dovi_tool.

    Returns (ranges, pictures): ranges is [(first picture, last picture, crop dict)] in decode order for stretches with a non-zero
    active area, and pictures is how many pictures had a Dolby Vision record. Raises RuntimeError when a tool fails. The numbers
    dovi_tool reports are range-checked by the caller (`level5_runs`)."""
    # A private folder for dovi_tool's files.
    with tempfile.TemporaryDirectory(prefix='meedya-l5-') as folder:
        # Where the records and the report go.
        records, report = str(Path(folder) / 'rpu.bin'), str(Path(folder) / 'level5.json')
        # Copy the track out as raw HEVC.
        command = [tools['ffmpeg'], '-v', 'error', '-nostdin']
        # A later start.
        if start:
            # Seek before the input, the same way `picture_times` does (#620).
            command += _seek_options(start)
        # The rest.
        command += ['-i', str(path), '-map', f'0:{stream["index"]}', '-c', 'copy', '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-']
        # A limit in pictures.
        if limit:
            # Stop ffmpeg after this many.
            command[command.index('-bsf:v'):command.index('-bsf:v')] = ['-frames:v', str(limit)]
        # Extract the records from the pipe.
        extract = [dovi_tool, 'extract-rpu', '-o', records] + (['-l', str(limit)] if limit else []) + ['-']
        # Start both programs.
        with tempfile.TemporaryFile() as errors:
            # ffmpeg writes to the pipe.
            first = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)
            # dovi_tool reads it.
            second = subprocess.Popen(extract, stdin=first.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            # Only dovi_tool holds the read end now.
            first.stdout.close()
            # Wait for dovi_tool.
            try:
                # Its text.
                _, failure = second.communicate()
            # Always end ffmpeg: it may still be writing when dovi_tool stopped early.
            finally:
                # Stop it if it is running.
                if first.poll() is None:
                    # Politely.
                    first.terminate()
                # Wait.
                first.wait()
            # dovi_tool failed.
            if second.returncode:
                # Plain message.
                raise RuntimeError('dovi_tool could not read the Dolby Vision records: ' + failure.decode(errors='replace').strip()[:200])
        # No records at all (not Dolby Vision, or none readable).
        if not Path(records).is_file():
            # Nothing found.
            return [], 0
        # Ask for the Level 5 active areas.
        done = subprocess.run([dovi_tool, 'export', '-i', records, '-d', f'level5={report}'], capture_output=True, timeout=300)
        # Failure.
        if done.returncode or not Path(report).is_file():
            # Plain message.
            raise RuntimeError('dovi_tool could not report the Level 5 areas: ' + done.stderr.decode(errors='replace').strip()[:200])
        # The report is untrusted data: bounded size, strict shape.
        if Path(report).stat().st_size > 64 * 1024 * 1024:
            # Too large to be sane.
            raise RuntimeError('the Level 5 report is larger than expected')
        # Read it.
        data = json.loads(Path(report).read_text(encoding='utf-8'))
        # How many pictures had a record: dovi_tool lists them in the edit ranges.
        return _level5_ranges(data)


def _level5_ranges(data, count=None):
    """(ranges, pictures) from dovi_tool's Level 5 report, with every number range-checked. Raises RuntimeError on a wrong shape.

    count: how many pictures the video has, when known. A report that is only the key "all" covers every picture: its last picture is
    count - 1, or, when the count is not known, a bound far past the end that `level5_runs` cuts back to the real last picture (#620)."""
    # The block.
    area = data.get('active_area') if isinstance(data, dict) else None
    # Wrong shape.
    if not isinstance(area, dict) or not isinstance(area.get('presets', []), list) or not isinstance(area.get('edits', {}), dict):
        # Plain message.
        raise RuntimeError('the Level 5 report has an unexpected shape')
    # Presets by id.
    presets = {}
    # Each preset.
    for item in area.get('presets', []):
        # Four whole, non-negative sides within the picture bound.
        if not isinstance(item, dict) or any(not display_section._whole(item.get(key)) or not 0 <= item[key] <= display_section.MAX_SIDE
                                              for key in ('id', 'left', 'right', 'top', 'bottom')):
            # A hostile value.
            raise RuntimeError('the Level 5 report has an area that is not whole numbers')
        # Keep it.
        presets[item['id']] = {'left': item['left'], 'top': item['top'], 'right': item['right'], 'bottom': item['bottom']}
    # The ranges.
    ranges, pictures = [], 0
    # Each edit: "a-b", "n" or "all" -> preset id.
    for key, preset in area.get('edits', {}).items():
        # The preset must exist.
        if not display_section._whole(preset) or preset not in presets:
            # Unknown preset.
            raise RuntimeError('the Level 5 report names an area it does not define')
        # A range, a single picture, or all.
        text = str(key)
        # Parse it.
        try:
            # "all" has no end here: use the count below.
            if text == 'all':
                # Marker.
                first, last = 0, None
            # "a-b".
            elif '-' in text:
                # Two numbers.
                first, last = (int(part) for part in text.split('-', 1))
            # "n".
            else:
                # One picture.
                first = last = int(text)
        # Not numbers.
        except ValueError:
            # Hostile key.
            raise RuntimeError('the Level 5 report has a picture range that is not a number') from None
        # Sane order and size.
        if first < 0 or (last is not None and (last < first or last > MAX_PICTURES)):
            # Hostile range.
            raise RuntimeError('the Level 5 report has a picture range out of bounds')
        # Keep it with its area.
        ranges.append((first, last, presets[preset]))
        # How far the records reach.
        pictures = max(pictures, (last if last is not None else 0) + 1)
    # In picture order.
    ranges.sort(key=lambda item: item[0])
    # An "all" range ends at the last picture of the others, or is the one range.
    # (A bare "all": the whole video, counted or bounded.)
    ranges = [(first, last if last is not None else (max(pictures - 1, 0) if pictures > 1 else (count - 1 if count else MAX_PICTURES)), crop)
              for first, last, crop in ranges]
    # Only stretches that cut something.
    return [(first, last, crop) for first, last, crop in ranges if any(crop.values())], pictures


def level5_runs(ranges, frame_times, stored, end_ns=None, notes=None):
    """Runs from Level 5 ranges (see `level5_scan`). A box that breaks the picture rules is left out with a note in `notes`.

    dovi_tool lists the pictures of a stream in the order they are SHOWN (it puts them in that order when it extracts them), so with
    B-frames picture n of a range is the n-th picture in time, not the n-th stored one. `frame_times` may come in either order: when
    every picture has a time they are sorted here, so a range edge lands on the right pictures (#618, stage 7)."""
    # Times in order.
    ordered = sorted(t for t in frame_times if t is not None)
    # Every picture has a time: the ranges count pictures in shown order.
    if len(ordered) == len(frame_times):
        # Use the shown order.
        frame_times = ordered
    # The runs.
    runs = []
    # Each range.
    for first, last, crop in ranges:
        # The same rule the section applies.
        why = display_section._check_crop(crop, stored[0], stored[1])
        # Wrong.
        if why:
            # Say so.
            if notes is not None:
                # A note.
                notes.append(f'Dolby Vision picture area (Level 5): {why}, so it was not used')
            # Skip.
            continue
        # Its times; a range that runs past the last picture (a bare "all") ends at the last picture.
        span = _span(first, min(last, len(frame_times) - 1), frame_times, ordered, end_ns)
        # Unknown.
        if span is None:
            # Skip.
            continue
        # The run.
        runs.append({'start': span[0], 'end': span[1], 'crop': dict(crop), 'source': 'dolby-vision-level5', 'confirmed': False,
                     'confidence': 100})
    # No overlap inside the source.
    return _tidy(runs)


# ----------------------------------------------------------------------------------------------- reading one file
def _stream_start(path, stream, tools):
    """The start time of the FILE in whole nanoseconds (what ffmpeg -ss is measured from), or None when it is not stated. It is the
    file's start, not the video track's: audio that starts before the video moves the file's start, and times are measured from the
    start of the file (spec 13.6).

    Raises nothing for an odd answer; a missing or unreadable start counts as 0 for the caller."""
    # Ask for the one number.
    done = subprocess.run([tools['ffprobe'], '-v', 'error', '-show_entries', 'format=start_time',
                           '-of', 'csv=p=0', str(path)], capture_output=True, text=True, timeout=120)
    # A failure or N/A means no offset.
    return _ns(done.stdout.strip().split('\n')[0].split(',')[0]) if not done.returncode and done.stdout.strip() else None


def picture_times(path, stream, tools, limit=None, start=None):
    """The presentation time in nanoseconds of each picture of a video track, in the order the pictures are stored (decode order).

    limit / start: as for `afd_scan`. An unknown time is None. A read that begins at `start` lists the packets with ffmpeg (the same
    program and seek as `afd_scan` and `level5_scan`), so its times belong to the same pictures as their codes. Raises RuntimeError
    when the program fails or does not finish in time."""
    # Times are measured from the start of the file (spec 13.6), so a stream that begins at 3001 s still starts at 0.
    origin = _stream_start(path, stream, tools)
    # A window that starts later is listed by ffmpeg, which seeks exactly as the code readers do.
    if start:
        # Times arrive as text in the stream's time base.
        times = _framecrc_times(path, stream, tools, limit, start)
    else:
        # Packets, one per picture.
        command = [tools['ffprobe'], '-v', 'error', '-select_streams', str(stream['index']), '-show_entries', 'packet=pts_time', '-of', 'csv=p=0']
        # A bounded window.
        if limit:
            # The first N packets.
            command += ['-read_intervals', f'%+#{limit}']
        # The file.
        command.append(str(path))
        # Run it.
        try:
            # Bounded, so a stuck network drive does not hang the job.
            done = subprocess.run(command, capture_output=True, text=True, timeout=PICTURE_LIST_TIMEOUT)
        # Too slow: say so plainly.
        except subprocess.TimeoutExpired:
            # The reader's own words, which the callers turn into a note.
            raise RuntimeError(TIMEOUT_WORDS) from None
        # Failure.
        if done.returncode:
            # Plain message.
            raise RuntimeError('ffprobe could not list the pictures: ' + done.stderr.strip()[:200])
        # One time per line (a trailing comma may appear with extra columns).
        times = [_ns(line.split(',')[0]) for line in done.stdout.splitlines() if line.strip()]
    # From the start of the file.
    times = [None if t is None else max(0, t - (origin or 0)) for t in times]
    # The window's limit.
    return times[:limit] if limit else times


# How long listing the pictures of a file may take, in seconds, and the plain words when it takes longer.
PICTURE_LIST_TIMEOUT = 600
TIMEOUT_WORDS = f'listing the pictures took longer than {PICTURE_LIST_TIMEOUT // 60} minutes and was stopped'


# The picture times (nanoseconds, file time) of a video track from a window that starts at `start` seconds, listed with ffmpeg's
# "framecrc" output so the seek is the one `afd_scan` uses. Input: the file, the stream, the tools, a picture limit or None, the start.
# Output: one time per picture in stored order (None when a time is not stated). Raises RuntimeError when ffmpeg fails or is too slow.
def _framecrc_times(path, stream, tools, limit, start):
    # The same input options as the code readers, then the one track copied to the framecrc muxer, which prints one line per packet.
    command = [tools['ffmpeg'], '-v', 'error', '-nostdin', *_seek_options(start), '-i', str(path), '-map', f'0:{stream["index"]}', '-c', 'copy']
    # The same picture limit.
    if limit:
        # Stop after this many.
        command += ['-frames:v', str(limit)]
    # Print to standard output.
    command += ['-f', 'framecrc', '-']
    # Run it.
    try:
        # Bounded.
        done = subprocess.run(command, capture_output=True, text=True, timeout=PICTURE_LIST_TIMEOUT)
    # Too slow.
    except subprocess.TimeoutExpired:
        # The reader's own words.
        raise RuntimeError(TIMEOUT_WORDS) from None
    # Failure.
    if done.returncode:
        # Plain message.
        raise RuntimeError('ffmpeg could not list the pictures: ' + done.stderr.strip()[:200])
    # The time base is on a "#tb 0: n/d" line.
    base = Fraction(1, 90000)
    # The times.
    times = []
    # Each line.
    for line in done.stdout.splitlines():
        # The time base line.
        if line.startswith('#tb'):
            # Parse "n/d".
            try:
                # The ratio.
                base = Fraction(line.split(':', 1)[1].strip())
            # An odd line: keep the default.
            except (ValueError, ZeroDivisionError):
                # Nothing.
                pass
            # Next.
            continue
        # Other comments.
        if line.startswith('#') or not line.strip():
            # Skip.
            continue
        # The columns are: stream, dts, pts, duration, size, crc.
        columns = [part.strip() for part in line.split(',')]
        # A short line has no pts.
        try:
            # The presentation time in nanoseconds.
            times.append(int(Fraction(int(columns[2])) * base * 1_000_000_000))
        # NOPTS or a short line.
        except (ValueError, IndexError):
            # Unknown.
            times.append(None)
    # One per picture.
    return times


def _has_dolby_vision(stream):
    """True when FFprobe reports a Dolby Vision configuration record on the stream."""
    # Side data entries.
    return any('DOVI' in str(item.get('side_data_type', '')) for item in (stream.get('side_data_list') or []))


def _sar(stream):
    """The sample aspect ratio of a stream as a Fraction, or None for square or unknown."""
    # The text "n:d".
    text = str(stream.get('sample_aspect_ratio') or '')
    # Parse.
    try:
        # Two whole numbers.
        top, bottom = (int(part) for part in text.split(':'))
    # Missing or odd.
    except ValueError:
        # Square.
        return None
    # A sane ratio only.
    return Fraction(top, bottom) if top > 0 and bottom > 0 and top != bottom else None


def _windows(mode, duration):
    """The (start seconds, picture limit) windows to read: the whole file for `full`, or the first pictures plus three later windows."""
    # Everything.
    if mode == 'full':
        # One window, no limit.
        return [(None, None)]
    # The first pictures.
    windows = [(None, SAMPLE_FIRST)]
    # Later windows, when the length is known.
    if duration:
        # A quarter, a half, three quarters.
        windows += [(float(share * Fraction(duration, 1_000_000_000)), SAMPLE_WINDOW) for share in SAMPLE_SHARES]
    # The list.
    return windows


def read_signals(path, movie, tools, mode='sampled'):
    """Read every picture-area signal of a file. Returns {'runs': [...], 'notes': [...], 'sampled': bool}.

    mode: `sampled` (for Properties: the first 2,000 pictures plus 500 at a quarter, half and three quarters of the file) or `full` (at
    job time: every picture). `sampled` in the answer is True when not every picture was read; such runs must not be saved to a sidecar.
    tools: `ffmpeg`, `ffprobe` and optionally `dovi_tool`. Never raises: a failing read becomes a note."""
    # Container signals first; they need no pass over the pictures.
    runs, notes = container_signals(path, movie)
    # The main video.
    stream = _main_video(movie)
    # The size the section records.
    stored = display_section.stored_size(movie)
    # Nothing more to read.
    if stream is None or stored is None:
        # Done.
        return {'runs': runs, 'notes': notes, 'sampled': False}
    # The codec decides what is read.
    codec = stream.get('codec_name')
    # AFD for H.264 and HEVC; Level 5 for HEVC with Dolby Vision.
    want_afd = codec in CODECS
    # Dolby Vision, and the program that reads it.
    want_l5 = codec == 'hevc' and _has_dolby_vision(stream)
    # The program.
    dovi = find_dovi_tool(tools) if want_l5 else None
    # Missing program: say so once.
    if want_l5 and not dovi:
        # The plain words Properties shows.
        notes.append('Dolby Vision picture area not read: the dovi_tool program was not found.')
        # Not read.
        want_l5 = False
    # Nothing to scan.
    if not (want_afd or want_l5):
        # Done.
        return {'runs': runs, 'notes': notes, 'sampled': False}
    # The sample aspect ratio and the file's length.
    sar, duration = _sar(stream), _duration_ns(movie)
    # Whether every picture was read.
    sampled = False
    # Runs of the pictures scanned.
    found = []
    # Each window.
    for number, (start, limit) in enumerate(_windows(mode, duration)):
        # Any failure is a note.
        try:
            # The picture times of the window.
            times = picture_times(path, stream, tools, limit, start)
            # Fewer pictures than the limit: the window reached the end of the file.
            reached = limit is None or len(times) < limit
            # The first window reading everything means the file was fully read.
            if number == 0 and reached:
                # No more windows are needed.
                windows_done = True
            # Otherwise more windows follow.
            else:
                # Not complete.
                windows_done = False
                # Say so.
                sampled = True
            # The end of the last run in the window.
            ordered = sorted(t for t in times if t is not None)
            # One picture period.
            gaps = [b - a for a, b in zip(ordered, ordered[1:]) if b > a]
            # The end after the last picture.
            end_ns = (ordered[-1] + min(gaps)) if ordered and gaps else None
            # For a full read, the file's length when it is later.
            if limit is None and duration and (end_ns is None or duration > end_ns):
                # The length.
                end_ns = duration
            # AFD.
            if want_afd:
                # The messages.
                entries, _, skipped = afd_scan(path, stream, tools, limit, start)
                # Malformed ones are said once.
                if skipped and not any('malformed' in note for note in notes):
                    # A note.
                    notes.append(f'Picture-shape flag (AFD): {skipped} message(s) were short or malformed and were skipped')
                # The runs.
                found += afd_runs(entries, times, stored, sar, end_ns)
            # Level 5.
            if want_l5:
                # The ranges.
                ranges, _ = level5_scan(path, stream, dovi, tools, limit, start)
                # The runs.
                found += level5_runs(ranges, times, stored, end_ns, notes)
        # A tool failed or the file is odd.
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
            # Plain note, no path.
            notes.append('Picture-area signals inside the pictures could not be read: ' + (TIMEOUT_WORDS if str(error) == TIMEOUT_WORDS
                                                                                            else error.__class__.__name__))
            # Stop reading.
            sampled = True
            # Done.
            break
        # Everything was in the first window.
        if windows_done:
            # No other windows.
            break
    # The runs, with no overlap inside a source (windows may touch).
    return {'runs': runs + _tidy(found), 'notes': notes, 'sampled': sampled}


def describe(runs, sampled, stored=None):
    """Plain-English text for Properties: {fact id: text} for the runs found. `sampled` adds the words 'on the sampled pictures'.
    `stored` is the (width, height) of the picture, used to say what an MP4 clean aperture shows."""
    # The words that mark a partial read.
    tail = ', on the sampled pictures' if sampled else ''
    # The pieces of each fact, in time order.
    pieces = {}
    # Each run.
    for run in runs:
        # The crop in words.
        crop = run.get('crop') or {}
        # Pixels cut.
        # A container crop comes from the file's header, not from the pictures, so it covers the whole film even when the pictures were only
        # sampled (#620).
        whole = run['source'] in ('mkv-pixelcrop', 'mp4-clap') and run['start'] == 0
        # 'cut' reads naturally for a container crop; Level 5 names the area only.
        verb = 'cut ' if run['source'] in ('mkv-pixelcrop', 'mp4-clap') else ''
        # Each pair of sides.
        cut = ' and '.join(text for text in (_side_words(crop, 'top', 'bottom', verb + 'above and below'),
                                              _side_words(crop, 'left', 'right', verb + 'left and right')) if text)
        # The span in words.
        span = 'whole film' if whole else f'from {_clock(run["start"])} to {_clock(run["end"])}'
        # The fact each source belongs to.
        fact = {'mkv-pixelcrop': 'video.crop_mkv', 'mp4-clap': 'video.crop_mp4', 'dolby-vision-level5': 'video.dolby_vision_level5',
                'afd': 'video.afd'}.get(run['source'])
        # Not a signal this reads.
        if fact is None:
            # Skip.
            continue
        # AFD names its code; the others say what is cut.
        if run['source'] == 'afd':
            # The code in words.
            text = f'{AFD_WORDS.get(run.get("code"), "reserved value")} (code {run.get("code")}), {span}'
        # An MP4 clean aperture says what it shows.
        elif run['source'] == 'mp4-clap' and stored:
            # Shown size against stored size.
            text = f'shows {stored[0] - crop["left"] - crop["right"]} by {stored[1] - crop["top"] - crop["bottom"]} of {stored[0]} by {stored[1]}'
        # A Matroska crop or Level 5.
        else:
            # Words.
            text = f'{cut}, {span}'
        # Keep it.
        pieces.setdefault(fact, []).append(text)
    # One text per fact; the tail only where a pass over the pictures was sampled.
    return {fact: '; '.join(texts) + (tail if fact in ('video.afd', 'video.dolby_vision_level5') else '') for fact, texts in pieces.items()}


def _side_words(crop, one, two, words):
    """'138 pixels above and below' when both sides are equal, else the two numbers; '' when nothing is cut on those sides."""
    # The two numbers.
    a, b = crop.get(one, 0), crop.get(two, 0)
    # Nothing.
    if not a and not b:
        # No words.
        return ''
    # Equal sides.
    if a == b:
        # One number.
        return f'{a} pixels {words}'
    # Different sides.
    return f'{a} and {b} pixels ({one} and {two})'


def _clock(nanoseconds):
    """Hours, minutes and seconds such as 1:35:12 from whole nanoseconds."""
    # Whole seconds.
    seconds = nanoseconds // 1_000_000_000
    # The text.
    return f'{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'
