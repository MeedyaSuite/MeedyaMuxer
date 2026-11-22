"""Generate media-adjacent Jellyfin 320px JPEG preview sheets."""
import math
from pathlib import Path
import subprocess

INTERVAL = 10
WIDTH = 320
GRID = 10


def generate(source, stream, folder, ffmpeg, probe, duration):
    tile_dir = Path(folder) / f'{WIDTH} - {GRID}x{GRID}'
    tile_dir.mkdir(parents=True)
    vf = (f'fps=1/{INTERVAL}:start_time=0:round=up:eof_action=pass,'
          f'scale={WIDTH}:-2:flags=lanczos,setsar=1,tile={GRID}x{GRID}:color=black')
    cmd = [ffmpeg, '-v', 'error', '-nostdin', '-xerror', '-threads', '4', '-i', str(source),
           '-map', f'0:{stream["index"]}', '-an', '-sn', '-dn', '-filter_threads', '2',
           '-vf', vf, '-c:v', 'mjpeg', '-q:v', '4', '-threads', '1',
           '-start_number', '0', str(tile_dir / '%d.jpg')]
    subprocess.run(cmd, check=True)
    files = sorted(tile_dir.glob('*.jpg'), key=lambda f: int(f.stem))
    expected = math.ceil(duration / (INTERVAL * GRID * GRID))
    if len(files) != expected or [f.stem for f in files] != list(map(str, range(expected))):
        raise ValueError('Trickplay sheet count does not match the video runtime.')
    sizes = set()
    for image in files:
        image_stream = probe(image)['streams'][0]
        if image_stream['codec_name'] != 'mjpeg':
            raise ValueError('A trickplay sheet is not a JPEG.')
        sizes.add((image_stream['width'], image_stream['height']))
    if len(sizes) != 1:
        raise ValueError('Trickplay sheets have inconsistent dimensions.')
    width, height = sizes.pop()
    if width != WIDTH * GRID or height <= 0 or height % GRID:
        raise ValueError('Unexpected trickplay grid dimensions.')
    return {'format': 'jellyfin-jpeg', 'path': str(Path(folder).name / Path(tile_dir.name)),
            'interval_ms': INTERVAL * 1000, 'tile_columns': GRID, 'tile_rows': GRID,
            'thumbnail_width': WIDTH, 'thumbnail_height': height // GRID,
            'sheets': len(files), 'source_stream': stream['index']}
