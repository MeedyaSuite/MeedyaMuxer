# Builds small synthetic clips for the picture-area tests: a crop, a clean aperture, AFD messages and Dolby Vision Level 5 (#618).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Test fixture maker, not part of the app.

Every clip is generated at test time from FFmpeg's test pattern (`testsrc2`) in a folder the caller gives, so no real media is used.
The AFD inserter is a small Annex B rewriter based on the public ATSC A/53 Part 4 layout; it exists only here, to make test files.
Each maker returns the path of the clip, or None when a needed tool (FFmpeg encoder, mkvmerge, dovi_tool) is missing, so the tests can
skip with a reason."""
# json: the dovi_tool settings files.
import json
# re: finds start codes.
import re
# shutil: finds programs.
import shutil
# subprocess: runs the tools.
import subprocess
# Path: file names.
from pathlib import Path

# The programs, as found on this Mac (the same places the app looks).
FFMPEG = shutil.which('ffmpeg') or '/opt/homebrew/bin/ffmpeg'
# ffprobe.
FFPROBE = shutil.which('ffprobe') or '/opt/homebrew/bin/ffprobe'
# MKVToolNix's muxer.
MKVMERGE = shutil.which('mkvmerge') or '/opt/homebrew/bin/mkvmerge'
# dovi_tool.
DOVI = shutil.which('dovi_tool') or '/opt/homebrew/bin/dovi_tool'
# The test picture size and frame rate; small, so every test is quick.
WIDTH, HEIGHT, RATE = 640, 360, 25


def have(path):
    """True when `path` names a runnable file."""
    # Exists and is a file.
    return bool(path) and Path(path).is_file()


def encoders():
    """The names of the encoders this FFmpeg has, as a set (empty when FFmpeg is missing)."""
    # Ask FFmpeg.
    try:
        # The list.
        out = subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True, text=True, timeout=30).stdout
    # No FFmpeg.
    except OSError:
        # Nothing.
        return set()
    # The second word of each line is the name.
    return {line.split()[1] for line in out.splitlines() if len(line.split()) > 1}


def run(*command):
    """Run a tool quietly; raises on failure."""
    # Fail loudly: a broken fixture is a test error, not a skip.
    subprocess.run([str(part) for part in command], check=True, capture_output=True, timeout=300)


def base_clip(folder, codec='libx264', seconds=4, name=None):
    """A test-pattern MP4 of `codec` (libx264 or libx265) with B-frames, `seconds` long. Returns its path or None when the encoder is missing."""
    # The encoder must exist.
    if codec not in encoders():
        # Skip.
        return None
    # The file.
    path = Path(folder) / (name or f'base-{codec}.mp4')
    # Reuse.
    if path.exists():
        # Done.
        return path
    # Extra options for HEVC: a closed GOP and a quiet encoder log, so the raw stream cuts cleanly.
    extra = ['-x265-params', 'log-level=error:open-gop=0:keyint=25'] if codec == 'libx265' else ['-g', '25']
    # Make it.
    run(FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=size={WIDTH}x{HEIGHT}:rate={RATE}:duration={seconds}', '-c:v', codec,
        '-bf', '2', '-pix_fmt', 'yuv420p10le' if codec == 'libx265' else 'yuv420p', *extra, '-tag:v', 'hvc1' if codec == 'libx265' else 'avc1', path)
    # The path.
    return path


def mkv_with_crop(folder, top=40, bottom=40):
    """An MKV whose video has PixelCropTop and PixelCropBottom set. None when mkvmerge or x264 is missing."""
    # Needs both.
    base = base_clip(folder)
    # Skip.
    if base is None or not have(MKVMERGE):
        # Missing tool.
        return None
    # The file.
    path = Path(folder) / 'crop.mkv'
    # Mux with the crop.
    run(MKVMERGE, '-q', '-o', path, '--cropping', f'0:0,{top},0,{bottom}', base)
    # The path.
    return path


def mp4_with_clap(folder):
    """An MP4 whose picture description carries a clean aperture (made by FFmpeg from an MKV crop). None when it does not."""
    # The MKV with a crop.
    mkv = mkv_with_crop(folder)
    # Skip.
    if mkv is None:
        # Missing tool.
        return None
    # The file.
    path = Path(folder) / 'clap.mp4'
    # Copy into MP4: recent FFmpeg writes a clap box from the crop.
    run(FFMPEG, '-v', 'error', '-y', '-i', mkv, '-c', 'copy', path)
    # Is there a clap box? An older FFmpeg writes none.
    return path if b'clap' in path.read_bytes() else None


def _units(data):
    """[(begin, end, first byte after the start code)] of every NAL unit in an Annex B stream."""
    # Start codes.
    starts = [m.start() for m in re.finditer(b'\x00\x00\x01', data)]
    # The units.
    units = []
    # Each one, a leading zero belonging to a four-byte start code.
    for i, s in enumerate(starts):
        # Where it begins.
        b = s - 1 if s > 0 and data[s - 1] == 0 else s
        # Where it ends.
        e = (starts[i + 1] - (1 if data[starts[i + 1] - 1] == 0 else 0)) if i + 1 < len(starts) else len(data)
        # Keep it.
        units.append((b, e, data[s + 3]))
    # All of them.
    return units


def afd_sei(codec, code, flag=True, payload_override=None):
    """One AFD SEI NAL unit (with a four-byte start code) for H.264 or HEVC. `code` is the 4-bit AFD code; `flag` False writes the flag off."""
    # country USA, provider ATSC, identifier DTG1, then afd_data().
    data = bytes([0b01000001, 0xF0 | code]) if flag else bytes([0b00000001])
    # T.35 payload.
    payload = payload_override if payload_override is not None else bytes([0xB5, 0x00, 0x31]) + b'DTG1' + data
    # payloadType 4, size, payload, stop bit.
    body = bytes([4, len(payload)]) + payload + b'\x80'
    # NAL header: H.264 SEI (6) or HEVC prefix SEI (39).
    header = b'\x06' if codec == 'h264' else b'\x4e\x01'
    # The unit.
    return b'\x00\x00\x00\x01' + header + body


def insert_afd(codec, source, target, codes):
    """Write an Annex B stream like `source` with an AFD message before the first slice of each picture: `codes` maps picture number to a
    unit made by afd_sei (pictures not listed get none). Pictures are counted in stream order."""
    # The bytes.
    data = Path(source).read_bytes()
    # Output and the picture counter.
    out, picture = bytearray(), 0
    # Each unit.
    for begin, end, head in _units(data):
        # Is it a picture's first slice?
        if codec == 'h264':
            # Slice types 1 and 5.
            vcl = (head & 0x1F) in (1, 5)
            # first_mb_in_slice == 0 sets the top bit of the next byte.
            first = vcl and (data[data.find(b'\x00\x00\x01', begin) + 4] & 0x80)
        # HEVC.
        else:
            # VCL units are types below 32.
            vcl = ((head >> 1) & 0x3F) < 32
            # first_slice_segment_in_pic_flag.
            first = vcl and (data[data.find(b'\x00\x00\x01', begin) + 5] & 0x80)
        # A new picture: put its message in first.
        if first:
            # Only the pictures listed.
            if picture in codes:
                # The message.
                out += codes[picture]
            # Next picture.
            picture += 1
        # The unit itself.
        out += data[begin:end]
    # Save.
    Path(target).write_bytes(bytes(out))


def clip_with_afd(folder, codec, codes, suffix='.mp4', name='afd'):
    """A clip of `codec` ('h264' or 'hevc') with AFD messages: `codes` maps picture number (stream order) to the unit from afd_sei. None when
    the encoder is missing."""
    # The source clip.
    base = base_clip(folder, 'libx264' if codec == 'h264' else 'libx265')
    # Skip.
    if base is None:
        # Missing encoder.
        return None
    # Raw stream, edited stream, final file.
    raw, edited, path = Path(folder) / f'{name}.{codec}', Path(folder) / f'{name}-afd.{codec}', Path(folder) / f'{name}-{codec}{suffix}'
    # Raw Annex B.
    run(FFMPEG, '-v', 'error', '-y', '-i', base, '-map', '0:v:0', '-c', 'copy', '-bsf:v', f'{codec}_mp4toannexb', '-f', codec, raw)
    # Put the messages in.
    insert_afd(codec, raw, edited, codes)
    # Back into a container, with the frame rate stated.
    run(FFMPEG, '-v', 'error', '-y', '-r', str(RATE), '-f', codec, '-i', edited, '-c', 'copy', *(['-tag:v', 'hvc1'] if codec == 'hevc' else []), path)
    # The path.
    return path


def dolby_vision_clip(folder, top=0, bottom=0, split=None, suffix='.mkv'):
    """An HEVC Dolby Vision profile 8.1 clip whose Level 5 active area is `top`/`bottom` pixels above and below for the first `split`
    pictures (all pictures when None) and zero after. None when libx265 or dovi_tool is missing."""
    # Needs both.
    base = base_clip(folder, 'libx265', name='dv-base.mp4')
    # Skip.
    if base is None or not have(DOVI) or not have(MKVMERGE):
        # Missing tool.
        return None
    # How many pictures there are.
    count = RATE * 4
    # Files.
    raw, rpu, edited, injected = (Path(folder) / n for n in ('dv.hevc', 'dv.rpu', 'dv-edit.rpu', 'dv-out.hevc'))
    # The settings: a Level 5 block of zeros as the default.
    (Path(folder) / 'dv-gen.json').write_text(json.dumps({
        'cm_version': 'V40', 'profile': '8.1', 'length': count,
        'level6': {'max_display_mastering_luminance': 1000, 'min_display_mastering_luminance': 1,
                   'max_content_light_level': 1000, 'max_frame_average_light_level': 400},
        'default_metadata_blocks': [{'Level5': {'active_area_left_offset': 0, 'active_area_right_offset': 0,
                                                  'active_area_top_offset': 0, 'active_area_bottom_offset': 0}}]}))
    # The edit: preset 1 is the area, applied to the first `split` pictures.
    (Path(folder) / 'dv-edit.json').write_text(json.dumps({'active_area': {'crop': False, 'presets': [
        {'id': 0, 'left': 0, 'right': 0, 'top': 0, 'bottom': 0}, {'id': 1, 'left': 0, 'right': 0, 'top': top, 'bottom': bottom}],
        'edits': {'all': 0, f'0-{(split if split is not None else count) - 1}': 1}}}))
    # Raw HEVC.
    run(FFMPEG, '-v', 'error', '-y', '-i', base, '-map', '0:v:0', '-c', 'copy', '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', raw)
    # Make the records, edit them, put them in.
    run(DOVI, 'generate', '-j', Path(folder) / 'dv-gen.json', '-o', rpu)
    # Edit.
    run(DOVI, 'editor', '-i', rpu, '-j', Path(folder) / 'dv-edit.json', '-o', edited)
    # Inject.
    run(DOVI, 'inject-rpu', '-i', raw, '--rpu-in', edited, '-o', injected)
    # The container: mkvmerge muxes raw HEVC with B-frames cleanly; an MP4 is copied from that MKV.
    mkv = Path(folder) / 'dv.mkv'
    # Mux.
    run(MKVMERGE, '-q', '-o', mkv, '--default-duration', f'0:{RATE}fps', injected)
    # An MKV was asked for.
    if suffix == '.mkv':
        # Done.
        return mkv
    # The MP4 copy.
    path = Path(folder) / f'dv{suffix}'
    # Copy.
    run(FFMPEG, '-v', 'error', '-y', '-i', mkv, '-c', 'copy', '-tag:v', 'hvc1', path)
    # The path.
    return path


def with_late_video(folder, source, suffix, delay, name=None):
    """A copy of `source` with a sine tone that starts at 0 and the video delayed by `delay` seconds, so the file starts with the
    audio and the video track starts later (as a television recording remuxed to MKV does). Returns the new path."""
    # The file.
    path = Path(folder) / ((name or Path(source).stem) + suffix)
    # The video is shifted with -itsoffset; the tone is made by lavfi and covers the whole clip.
    run(FFMPEG, '-v', 'error', '-y', '-itsoffset', str(delay), '-i', source, '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6',
        '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac', path)
    # The path.
    return path


def copy_as(folder, source, suffix, offset=None, name=None):
    """A stream copy of `source` in another container (for example `.ts`), optionally starting at `offset` seconds. A transport stream
    writes its own access-unit delimiters, as a broadcast recording does. Returns the new path."""
    # The file.
    path = Path(folder) / ((name or Path(source).stem) + suffix)
    # Extra options: a start offset moves every time stamp.
    extra = ['-output_ts_offset', str(offset)] if offset else []
    # Copy the video only.
    run(FFMPEG, '-v', 'error', '-y', '-i', source, '-map', '0:v:0', '-c', 'copy', *extra, path)
    # The path.
    return path
