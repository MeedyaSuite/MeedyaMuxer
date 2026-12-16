# Generate SDR JPEG contact sheets and report their layout for the library manifest.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generate media-adjacent Jellyfin 320px JPEG preview sheets."""
# How this file fits: src/engine/remux_helper.py (generate_preview) picks the video stream, works out whether it is HDR and calls
# generate() here. The sheets are "trickplay" (scrubbing previews) in the layout Jellyfin reads: JPEG contact sheets in a
# folder named "<thumbnail width> - <columns>x<rows>" (for example "320 - 10x10"), numbered 0.jpg, 1.jpg and so on, each sheet
# holding GRID x GRID thumbnails taken INTERVAL seconds apart. The returned dictionary is stored in the library manifest.
# FFmpeg is run through subprocess (https://docs.python.org/3/library/subprocess.html); the filters used are described at
# https://ffmpeg.org/ffmpeg-filters.html .
# math: ceil for the expected sheet count; pathlib: folders and file names; subprocess: run FFmpeg; tempfile: a scratch
# file for FFmpeg's error text.
# math: ceil rounds the sheet count up.
# math.ceil rounds a number up to the next whole number (https://docs.python.org/3/library/math.html).
import math
# Path: build folder and file paths.
from pathlib import Path
# subprocess: runs FFmpeg.
import subprocess
# tempfile: scratch file for FFmpeg error text.
import tempfile

# check_steps: tells the running check how far FFmpeg has got, so the bar moves while the sheets are made (#405).
import check_steps

# Seconds between two thumbnails (one every 10 seconds).
INTERVAL = 10
# Width of each thumbnail in pixels; the sheet is therefore WIDTH x GRID pixels wide (3200).
WIDTH = 320
# Thumbnails per row and rows per sheet, so 100 thumbnails (1000 seconds of video) fill one sheet.
GRID = 10


# generate(): make the sheets and check them. Inputs: source (media file path); stream (the probe entry of the video
# stream to use, with its 'index'); folder (where the sheet folder is created, parents included; it must not already
# contain "320 - 10x10"); ffmpeg (path of the ffmpeg program); probe (a function returning ffprobe JSON for a file, used to
# check each sheet); duration (video length in seconds, for the progress bar and the sheet count); hdr_transfer (None for
# SDR, or 'smpte2084' for PQ or 'arib-std-b67' for HLG so the picture is tone-mapped to SDR first).
# Output: a dictionary of the layout (format, relative path, interval, columns and rows, thumbnail size, sheet count,
# source stream, colour mode). Raises RuntimeError when FFmpeg fails (with its error text) and ValueError when the sheets
# found do not match the video length, are not SDR JPEG, differ in size or have an unexpected shape. Side effects:
# creates the sheet folder and JPEG files; reports progress through check_steps.
# Write Jellyfin preview sheets from the chosen stream and tone-map HDR where needed.
def generate(source, stream, folder, ffmpeg, probe, duration, hdr_transfer=None):
    # The sheet folder, for example '<folder>/320 - 10x10'.
    tile_dir = Path(folder) / f'{WIDTH} - {GRID}x{GRID}'
    # Create it (and any missing parents); this raises FileExistsError if it is already there, so old sheets are never mixed with new ones.
    tile_dir.mkdir(parents=True)
    # Resize filter: 320 wide, height chosen to keep the picture shape and rounded to an even number (-2); lanczos is a sharp resampling method.
    scale = f'scale={WIDTH}:-2:flags=lanczos'
    # HDR source: add colour conversion to the same filter.
    if hdr_transfer:
        # swscale's perceptual intent rolls off HDR highlights and maps the gamut
        # to sRGB before the 8-bit, full-range JPEG conversion.
        scale += (f':in_transfer={hdr_transfer}:out_transfer=iec61966-2-1'
                  ':out_primaries=bt709:out_color_matrix=bt601:out_range=full:intent=perceptual,format=yuvj420p')
    # Take one frame every INTERVAL seconds from time 0 (round=up picks the frame at or after each time; eof_action=pass lets the last frame through at the end of the video).
    vf = (f'fps=1/{INTERVAL}:start_time=0:round=up:eof_action=pass,'
          f'{scale},setsar=1,tile={GRID}x{GRID}:color=black')
    # -progress pipe:1 makes FFmpeg print 'out_time_us=<microseconds of video done>' lines on standard output.
    # The FFmpeg command as a list (no shell). -v error and -nostats keep the output small; -nostdin stops it reading the keyboard; -xerror stops at the first error; -progress pipe:1 writes progress lines on standard output; -threads limits CPU use.
    cmd = [ffmpeg, '-v', 'error', '-nostdin', '-xerror', '-progress', 'pipe:1', '-nostats', '-threads', '4',
           '-i', str(source),
           '-map', f'0:{stream["index"]}', '-an', '-sn', '-dn', '-filter_threads', '2',
           '-vf', vf, '-c:v', 'mjpeg', '-q:v', '4', '-threads', '1',
           '-start_number', '0', str(tile_dir / '%d.jpg')]
    # The error text goes to a temporary file (not a pipe) so that a lot of it cannot make FFmpeg wait for ever while this
    # function reads the progress lines.
    # A text temporary file that is deleted when the block ends; it holds FFmpeg's standard error.
    with tempfile.TemporaryFile(mode='w+t') as errors:
        # Start FFmpeg with its progress lines on a pipe that is read line by line.
        # Start FFmpeg: standard output is a pipe (progress lines) and standard error goes to the scratch file. Used as a context manager so the process is always cleaned up.
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            # Each progress line is 'key=value'.
            # Read progress lines until FFmpeg closes its output (when it ends).
            for line in process.stdout:
                # Only the time done is used; it is in microseconds (a value of N/A at the start is skipped).
                if line.startswith('out_time_us=') and line[12:].strip().lstrip('-').isdigit():
                    # Seconds of video done of the runtime.
                    # Report how much video has been done out of the total, so the check's progress bar moves.
                    check_steps.units(int(line[12:]) / 1e6, duration)
            # The exit status; non-zero means FFmpeg failed.
            returncode = process.wait()
        # Back to the start of the error text so that it can be read.
        errors.seek(0)
        # What FFmpeg said on standard error.
        error_text = errors.read()
    # FFmpeg exited with an error: name the stage and raise with FFmpeg's own message.
    if returncode:
        # Choose the wording by whether HDR tone-mapping was in use.
        context = 'HDR-to-SDR trickplay conversion' if hdr_transfer else 'Trickplay generation'
        # Raise RuntimeError (the caller shows it to the person; the job's other checks stop the save).
        raise RuntimeError(f'{context} failed. {error_text.strip()}')
    # List the sheets in numeric order (a text sort would put 10.jpg before 2.jpg).
    files = sorted(tile_dir.glob('*.jpg'), key=lambda f: int(f.stem))
    # How many sheets the video length needs: each sheet covers INTERVAL * GRID * GRID seconds (1000), rounded up.
    expected = math.ceil(duration / (INTERVAL * GRID * GRID))
    # The sheets must be exactly 0.jpg to N-1.jpg with no gap and no extra file.
    if len(files) != expected or [f.stem for f in files] != list(map(str, range(expected))):
        # Otherwise stop: the count does not match the video runtime.
        raise ValueError('Trickplay sheet count does not match the video runtime.')
    # Collect the distinct pixel sizes of the sheets.
    sizes = set()
    # Check every sheet with ffprobe.
    for image in files:
        # Ask ffprobe about this sheet and take its first (only) stream.
        image_stream = probe(image)['streams'][0]
        # Each sheet must be an MJPEG picture that is not marked as HDR (PQ or HLG), proving tone-mapping worked.
        if (image_stream['codec_name'] != 'mjpeg'
                or image_stream.get('color_transfer') in {'smpte2084', 'arib-std-b67'}):
            # Wrong codec or still HDR: refuse.
            raise ValueError('Expected an SDR JPEG trickplay sheet.')
        # Remember this sheet's (width, height).
        sizes.add((image_stream['width'], image_stream['height']))
    # All sheets must have the same size (the final sheet is padded by the tile filter with black).
    if len(sizes) != 1:
        # Raise when sizes differ.
        raise ValueError('Trickplay sheets have inconsistent dimensions.')
    # Take the one size.
    width, height = sizes.pop()
    # Width must be WIDTH x GRID (3200); the height must be positive and a whole multiple of GRID, so each thumbnail has an integer height.
    if width != WIDTH * GRID or height <= 0 or height % GRID:
        # Refuse unexpected shapes.
        raise ValueError('Unexpected trickplay grid dimensions.')
    # Build the manifest: relative path (folder name / sheet folder name), interval in milliseconds, grid, thumbnail size, count, the source stream index and the colour mode.
    return {'format': 'jellyfin-jpeg', 'path': str(Path(folder).name / Path(tile_dir.name)),
            'interval_ms': INTERVAL * 1000, 'tile_columns': GRID, 'tile_rows': GRID,
            'thumbnail_width': WIDTH, 'thumbnail_height': height // GRID,
            'sheets': len(files), 'source_stream': stream['index'],
            'color_mode': 'tone-mapped-sdr' if hdr_transfer else 'sdr'}
