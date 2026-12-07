# Generated clips with known cuts, black runs and silences for the suggest-chapters tests (#294, package S1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Nothing here uses real media. Every clip is made from FFmpeg test sources, 320 by 180 pictures, so that the whole set
is made in a few seconds. Each clip comes with a truth record, and `check` proves a clip against its own record (picture
count, strictly rising time stamps) before a test relies on it: an earlier attempt at a 23.976 picture-a-second clip lost
three pictures, and another repeated time stamps, so no clip is trusted unchecked.

The picture layout (picture numbers, from 0):
    0-299     test pattern A
    300-499   colour bars                     hard cut at 300
    500-549   black (50 pictures)             hard cut at 500, black run 500 to 549
    550-849   RGB test pattern                hard cut at 550 (the picture after the black)
    850-999   test pattern B, with ONE white picture at 925 (a flash, not a cut)
    1000-1099 Mandelbrot zoom                 hard cut at 1000
    1100-1124 a one-picture-a-step cross-fade from the zoom to the HD bars (gradual: not a cut)
    1125-1399 HD colour bars
Sound (video clips): a 440 Hz tone with digital silence over the black run (so it is "black and silence") and over two
further spans given in the truth record. Sound-only clips: a tone with two digital silences.
"""
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess

FFMPEG = shutil.which('ffmpeg')
FFPROBE = shutil.which('ffprobe')
AVAILABLE = bool(FFMPEG and FFPROBE)
SIZE = '320x180'
FRAMES = 1400

# Truth shared by every video clip (picture numbers).
CUTS = [300, 500, 550, 850, 1000]
BLACK_RUNS = [(500, 549)]
FLASH = 925
FADE = (1100, 1124)
RATES = {'25': '25', '23.976': '24000/1001', '29.97': '30000/1001'}


def run(*arguments):
    """Run a program and return its output; RuntimeError with its error text when it fails."""
    done = subprocess.run([str(item) for item in arguments], capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(done.stderr.decode(errors='replace')[-1500:])
    return done.stdout


def picture_times(path):
    """The presentation time of every picture of the first picture track, as Fractions, sorted."""
    data = json.loads(run(FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=time_base:packet=pts', '-of', 'json', path))
    base = Fraction(data['streams'][0]['time_base'])
    return sorted(Fraction(packet['pts']) * base for packet in data['packets'] if packet.get('pts') != 'N/A')


def check(path, frames=FRAMES):
    """Prove a clip against its own record: the number of pictures and strictly rising time stamps. Raises AssertionError."""
    times = picture_times(path)
    assert len(times) == frames, f'{Path(path).name}: {len(times)} pictures, wanted {frames}'
    assert all(a < b for a, b in zip(times, times[1:])), f'{Path(path).name}: time stamps do not rise'
    return times


def _spans(rate, first, last):
    """Seconds (start, end) covering pictures first to last inclusive at the rate."""
    fps = Fraction(RATES[rate])
    return float(first / fps), float((last + 1) / fps)


def _video_graph(fps):
    """The filter graph that builds the 1,400 pictures from sources (inputs 0 to 7), frame exact."""
    def cut(source, first, last, label):
        return (f'[{source}:v]trim=start_frame={first}:end_frame={last + 1},setpts=PTS-STARTPTS,fps={fps},'
                f'format=yuv420p[{label}]')

    parts = [
        cut(0, 0, 299, 'a'), cut(1, 0, 199, 'b'), cut(2, 0, 49, 'c'), cut(3, 0, 299, 'd'),
        cut(4, 0, 149, 'e0'),
        cut(6, 0, 99, 'g'),
        cut(6, 100, 124, 'h1'), cut(7, 0, 24, 'h2'),
        cut(7, 25, 299, 'i'),
    ]
    # The flash: one picture of the run is drawn white (a one-picture-long white box over the whole picture).
    parts.append(f"[e0]drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(n,{FLASH - 850})'[e]")
    parts.append('[h1][h2]blend=all_expr=\'A*(1-N/24)+B*(N/24)\',format=yuv420p[h]')
    order = ''.join(f'[{label}]' for label in ('a', 'b', 'c', 'd', 'e', 'g', 'h', 'i'))
    parts.append(f'{order}concat=n=8:v=1:a=0[v]')
    return ';'.join(parts)


def _sources(fps):
    """The lavfi inputs 0 to 7 of the picture graph."""
    return [f'testsrc2=s={SIZE}:r={fps}', f'smptebars=s={SIZE}:r={fps}', f'color=black:s={SIZE}:r={fps}',
            f'rgbtestsrc=s={SIZE}:r={fps}', f'testsrc=s={SIZE}:r={fps}', f'color=gray:s={SIZE}:r={fps}',
            f'mandelbrot=s={SIZE}:r={fps}', f'smptehdbars=s={SIZE}:r={fps}']


def _sound_filter(silences, seconds, rate=48000):
    """A 440 Hz tone with digital silence over each (start, end) span, as a lavfi source. The expression is worked out
    for every sample, so the silences start and end on exact samples (a volume filter with `enable` is only exact to a
    block of 1,024 samples)."""
    gate = '+'.join(f'between(t,{a:.9f},{b:.9f})' for a, b in silences) or '0'
    return f"aevalsrc=exprs='0.3*sin(2*PI*440*t)*not({gate})':s={rate}:d={seconds:.6f}"


def make_video(folder, rate='25', container='mkv', name=None):
    """Make one picture-and-sound clip. Returns (path, truth). The truth record has the picture numbers of the cuts,
    the black run, the flash and the fade, the silences in seconds, and the first picture of every run."""
    fps = RATES[rate]
    number = Fraction(fps)
    seconds = float(FRAMES / number)
    black_span = _spans(rate, *BLACK_RUNS[0])
    silences = [black_span, (8.0, 10.5), (seconds - 6.0, seconds - 3.5)]
    path = Path(folder) / (name or f'clip-{rate}.{container}')
    # The clip is the tone first, then the pictures, so that both are of the same length.
    sources = _sources(fps)
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y']
    for source in sources:
        command += ['-f', 'lavfi', '-i', source]
    command += ['-f', 'lavfi', '-i', _sound_filter(silences, seconds), '-filter_complex', _video_graph(fps),
                '-map', '[v]', '-map', f'{len(sources)}:a', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '20',
                '-g', '50', '-bf', '0', '-pix_fmt', 'yuv420p', '-c:a', 'flac' if container == 'mkv' else 'aac',
                '-fps_mode', 'passthrough', path]
    run(*command)
    times = check(path)
    truth = {'rate': rate, 'fps': float(number), 'frames': FRAMES, 'cuts': CUTS, 'blackRuns': BLACK_RUNS,
             'flash': FLASH, 'fade': FADE, 'silences': silences, 'seconds': seconds,
             'cutTimesNs': [round(times[index] * 1_000_000_000) for index in CUTS],
             'blackStartNs': round(times[BLACK_RUNS[0][0]] * 1_000_000_000),
             'blackEndNs': round(times[BLACK_RUNS[0][1] + 1] * 1_000_000_000)}
    return path, truth


def make_sound(folder, codec='flac', seconds=30):
    """Make a sound-only clip: a tone with digital silence at 5 to 8 s and 15 to 18 s. Returns (path, truth)."""
    extension = {'flac': 'flac', 'mp3': 'mp3', 'aac': 'm4a'}[codec]
    path = Path(folder) / f'sound.{extension}'
    silences = [(5.0, 8.0), (15.0, 18.0)]
    encoder = {'flac': ['-c:a', 'flac'], 'mp3': ['-c:a', 'libmp3lame', '-b:a', '128k'],
               'aac': ['-c:a', 'aac', '-b:a', '128k']}[codec]
    run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', _sound_filter(silences, seconds, 44100),
        *encoder, path)
    return path, {'silences': silences, 'seconds': seconds, 'codec': codec}


def make_all(folder):
    """The whole set for the tests: {name: (path, truth)}. Four picture clips (25 fps MKV, 25 fps MP4, 23.976 fps MKV,
    29.97 fps MP4) and three sound-only clips (FLAC, MP3, M4A)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    found = {}
    for rate, container in (('25', 'mkv'), ('25', 'mp4'), ('23.976', 'mkv'), ('29.97', 'mp4')):
        found[f'{rate}-{container}'] = make_video(folder, rate, container, f'clip-{rate}-{container}.{container}')
    for codec in ('flac', 'mp3', 'aac'):
        found[f'sound-{codec}'] = make_sound(folder, codec)
    return found


# One set per test process: building it takes a few seconds, so every test module shares it.
_shared = {}


def shared():
    """The whole set, made once per process in a scratch folder that is removed when the process ends."""
    if not _shared:
        import atexit
        import tempfile
        folder = tempfile.mkdtemp(prefix='suggest-fixtures-')
        atexit.register(shutil.rmtree, folder, True)
        _shared.update(make_all(folder))
    return _shared
