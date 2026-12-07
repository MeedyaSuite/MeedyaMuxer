# Generate SDR JPEG contact sheets and report their layout for the library manifest.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generate media-adjacent Jellyfin 320px JPEG preview sheets."""
import math
from pathlib import Path
import subprocess
import tempfile

# check_steps: tells the running check how far FFmpeg has got, so the bar moves while the sheets are made (#405).
import check_steps

INTERVAL = 10
WIDTH = 320
GRID = 10


# Write Jellyfin preview sheets from the chosen stream and tone-map HDR where needed.
def generate(source, stream, folder, ffmpeg, probe, duration, hdr_transfer=None):
    tile_dir = Path(folder) / f'{WIDTH} - {GRID}x{GRID}'
    tile_dir.mkdir(parents=True)
    scale = f'scale={WIDTH}:-2:flags=lanczos'
    if hdr_transfer:
        # swscale's perceptual intent rolls off HDR highlights and maps the gamut
        # to sRGB before the 8-bit, full-range JPEG conversion.
        scale += (f':in_transfer={hdr_transfer}:out_transfer=iec61966-2-1'
                  ':out_primaries=bt709:out_color_matrix=bt601:out_range=full:intent=perceptual,format=yuvj420p')
    vf = (f'fps=1/{INTERVAL}:start_time=0:round=up:eof_action=pass,'
          f'{scale},setsar=1,tile={GRID}x{GRID}:color=black')
    # -progress pipe:1 makes FFmpeg print 'out_time_us=<microseconds of video done>' lines on standard output.
    cmd = [ffmpeg, '-v', 'error', '-nostdin', '-xerror', '-progress', 'pipe:1', '-nostats', '-threads', '4',
           '-i', str(source),
           '-map', f'0:{stream["index"]}', '-an', '-sn', '-dn', '-filter_threads', '2',
           '-vf', vf, '-c:v', 'mjpeg', '-q:v', '4', '-threads', '1',
           '-start_number', '0', str(tile_dir / '%d.jpg')]
    # The error text goes to a temporary file (not a pipe) so that a lot of it cannot make FFmpeg wait for ever while this
    # function reads the progress lines.
    with tempfile.TemporaryFile(mode='w+t') as errors:
        # Start FFmpeg with its progress lines on a pipe that is read line by line.
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors, text=True) as process:
            # Each progress line is 'key=value'.
            for line in process.stdout:
                # Only the time done is used; it is in microseconds (a value of N/A at the start is skipped).
                if line.startswith('out_time_us=') and line[12:].strip().lstrip('-').isdigit():
                    # Seconds of video done of the runtime.
                    check_steps.units(int(line[12:]) / 1e6, duration)
            # The exit status; non-zero means FFmpeg failed.
            returncode = process.wait()
        # Back to the start of the error text so that it can be read.
        errors.seek(0)
        # What FFmpeg said on standard error.
        error_text = errors.read()
    if returncode:
        context = 'HDR-to-SDR trickplay conversion' if hdr_transfer else 'Trickplay generation'
        raise RuntimeError(f'{context} failed. {error_text.strip()}')
    files = sorted(tile_dir.glob('*.jpg'), key=lambda f: int(f.stem))
    expected = math.ceil(duration / (INTERVAL * GRID * GRID))
    if len(files) != expected or [f.stem for f in files] != list(map(str, range(expected))):
        raise ValueError('Trickplay sheet count does not match the video runtime.')
    sizes = set()
    for image in files:
        image_stream = probe(image)['streams'][0]
        if (image_stream['codec_name'] != 'mjpeg'
                or image_stream.get('color_transfer') in {'smpte2084', 'arib-std-b67'}):
            raise ValueError('Expected an SDR JPEG trickplay sheet.')
        sizes.add((image_stream['width'], image_stream['height']))
    if len(sizes) != 1:
        raise ValueError('Trickplay sheets have inconsistent dimensions.')
    width, height = sizes.pop()
    if width != WIDTH * GRID or height <= 0 or height % GRID:
        raise ValueError('Unexpected trickplay grid dimensions.')
    return {'format': 'jellyfin-jpeg', 'path': str(Path(folder).name / Path(tile_dir.name)),
            'interval_ms': INTERVAL * 1000, 'tile_columns': GRID, 'tile_rows': GRID,
            'thumbnail_width': WIDTH, 'thumbnail_height': height // GRID,
            'sheets': len(files), 'source_stream': stream['index'],
            'color_mode': 'tone-mapped-sdr' if hdr_transfer else 'sdr'}
