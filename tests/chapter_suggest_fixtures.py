# Generated clips with known cuts, black runs and silences for the suggest-chapters tests (#294, package S1).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fit in the project: shared fixtures for the suggest-chapters tests (tests/test_chapter_suggest_*.py). The detector under test
# looks for hard cuts, black runs and silences; these clips contain those at known positions, so a test can compare what
# is found with the recorded truth. Entry points: make_all() / shared() (the whole set), make_video(), make_sound(),
# check(). FFmpeg and ffprobe are required: AVAILABLE tells tests whether to skip.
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
# Fraction gives exact picture times (no float rounding), which matters for frame-exact checks.
from fractions import Fraction
# json parses ffprobe's JSON output.
import json
from pathlib import Path
import shutil
import subprocess

# Path of the ffmpeg program, or None if missing.
FFMPEG = shutil.which('ffmpeg')
# Path of ffprobe, or None if missing.
FFPROBE = shutil.which('ffprobe')
# True only when both exist; tests skip when it is False.
AVAILABLE = bool(FFMPEG and FFPROBE)
# Picture size of every clip: small so that the set builds in seconds.
SIZE = '320x180'
# Pictures in every video clip (see the layout in the module text above: 0 to 1399).
FRAMES = 1400

# Truth shared by every video clip (picture numbers).
# Hard cuts: the picture numbers where a new scene starts.
CUTS = [300, 500, 550, 850, 1000]
# The black run as (first, last) picture numbers; the sound is silent over it.
BLACK_RUNS = [(500, 549)]
# The single white picture inside the test pattern B run: a flash that must not count as a cut.
FLASH = 925
# The cross-fade picture numbers (first, last): a gradual change that must not count as a cut.
FADE = (1100, 1124)
# Frame rate names mapped to the exact fractions FFmpeg uses (23.976 is 24000/1001, 29.97 is 30000/1001).
RATES = {'25': '25', '23.976': '24000/1001', '29.97': '30000/1001'}


# Runs a program. Inputs: the command words (any type, converted to text). Output: its standard output as bytes.
# Raises RuntimeError with the last 1,500 characters of its error text if it fails, and a timeout error after 300 seconds.
def run(*arguments):
    """Run a program and return its output; RuntimeError with its error text when it fails."""
    # str() on every item so Path objects and numbers can be passed directly.
    done = subprocess.run([str(item) for item in arguments], capture_output=True, timeout=300)
    # A non-zero exit code means FFmpeg or ffprobe failed.
    if done.returncode:
        # Keep only the end of the error text (where the cause is); errors='replace' stops bad bytes causing a second error.
        raise RuntimeError(done.stderr.decode(errors='replace')[-1500:])
    return done.stdout


# Reads the time of every picture from the file with ffprobe. Input: path. Output: sorted list of Fractions in seconds.
# Used by check() and make_video() to prove frame counts and to place the truth in exact times.
def picture_times(path):
    """The presentation time of every picture of the first picture track, as Fractions, sorted."""
    # ffprobe prints each packet's pts (presentation time stamp, in units of the stream time base) as JSON; only the first video stream.
    data = json.loads(run(FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=time_base:packet=pts', '-of', 'json', path))
    # The time base is a fraction such as 1/25; multiplying a pts by it gives seconds.
    base = Fraction(data['streams'][0]['time_base'])
    # Skip packets without a pts ('N/A'); sort because the file stores pictures in decode order, not display order.
    return sorted(Fraction(packet['pts']) * base for packet in data['packets'] if packet.get('pts') != 'N/A')


# Proves a generated clip is trustworthy before any test uses it. Input: path and expected picture count.
# Output: the picture times. Raises AssertionError if the count is wrong or the times do not strictly rise.
def check(path, frames=FRAMES):
    """Prove a clip against its own record: the number of pictures and strictly rising time stamps. Raises AssertionError."""
    # All picture times.
    times = picture_times(path)
    # The count must match exactly: an earlier attempt at a 23.976 clip lost three pictures.
    assert len(times) == frames, f'{Path(path).name}: {len(times)} pictures, wanted {frames}'
    # Each time must be greater than the one before: another earlier attempt repeated time stamps.
    assert all(a < b for a, b in zip(times, times[1:])), f'{Path(path).name}: time stamps do not rise'
    # Return the times so make_video can reuse them without probing twice.
    return times


# Converts picture numbers into seconds. Inputs: a rate name from RATES, first and last picture numbers.
# Output: (start, end) seconds where end is the start of the picture after the last one, so the span covers it fully.
def _spans(rate, first, last):
    """Seconds (start, end) covering pictures first to last inclusive at the rate."""
    # The exact picture rate as a Fraction.
    fps = Fraction(RATES[rate])
    # Picture n starts at n divided by the rate; the end uses last + 1.
    return float(first / fps), float((last + 1) / fps)


# Builds the FFmpeg filter graph (a text description of how to join the sources) that makes the 1,400 pictures.
# Input: the picture rate text. Output: one string for -filter_complex. Each piece cuts a run of pictures out of one source.
def _video_graph(fps):
    """The filter graph that builds the 1,400 pictures from sources (inputs 0 to 7), frame exact."""
    # Helper: take pictures first..last of an input, restart their times at 0, force the rate, convert to yuv420p and name the result.
    def cut(source, first, last, label):
        # trim picks frames by number (end_frame is exclusive, so last + 1); setpts=PTS-STARTPTS restarts times at zero; fps fixes the rate.
        return (f'[{source}:v]trim=start_frame={first}:end_frame={last + 1},setpts=PTS-STARTPTS,fps={fps},'
                f'format=yuv420p[{label}]')

    # Pieces in play order: a (0-299 pattern A), b (colour bars), c (black), d (RGB pattern), e0 (pattern B), g (Mandelbrot), h1 and h2 (fade ends), i (HD bars).
    parts = [
        # Pictures 0-299 pattern A, 300-499 bars, 500-549 black and 550-849 RGB pattern.
        cut(0, 0, 299, 'a'), cut(1, 0, 199, 'b'), cut(2, 0, 49, 'c'), cut(3, 0, 299, 'd'),
        # Pictures 850-999: test pattern B, before the flash is drawn on it.
        cut(4, 0, 149, 'e0'),
        # Pictures 1000-1099: the Mandelbrot zoom.
        cut(6, 0, 99, 'g'),
        # The fade is made from 25 further Mandelbrot pictures and the first 25 HD bars pictures, blended below.
        cut(6, 100, 124, 'h1'), cut(7, 0, 24, 'h2'),
        # Pictures 1125-1399 of HD bars (the rest of that source).
        cut(7, 25, 299, 'i'),
    ]
    # The flash: one picture of the run is drawn white (a one-picture-long white box over the whole picture).
    # The flash: one picture of the run is drawn white (a one-picture-long white box over the whole picture).
    parts.append(f"[e0]drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(n,{FLASH - 850})'[e]")
    # Cross-fade: blend mixes the two inputs, moving from all A to all B across 25 pictures (N counts from 0 to 24).
    parts.append('[h1][h2]blend=all_expr=\'A*(1-N/24)+B*(N/24)\',format=yuv420p[h]')
    # The labels in play order, as [a][b]... for concat.
    order = ''.join(f'[{label}]' for label in ('a', 'b', 'c', 'd', 'e', 'g', 'h', 'i'))
    # Join the 8 pieces end to end into one video stream called [v]; a=0 means no sound in the concat.
    parts.append(f'{order}concat=n=8:v=1:a=0[v]')
    # Pieces are separated by semicolons in a filter graph.
    return ';'.join(parts)


# The FFmpeg 'lavfi' (virtual device) test sources, in input order 0 to 7: test pattern A, colour bars, black, RGB pattern,
# test pattern B, grey, Mandelbrot and HD colour bars. Input: picture rate text. Output: list of source descriptions.
# NOTE: input 5 (the grey source) is never used by _video_graph, which cuts from inputs 0, 1, 2, 3, 4, 6 and 7 only.
def _sources(fps):
    """The lavfi inputs 0 to 7 of the picture graph."""
    return [f'testsrc2=s={SIZE}:r={fps}', f'smptebars=s={SIZE}:r={fps}', f'color=black:s={SIZE}:r={fps}',
            f'rgbtestsrc=s={SIZE}:r={fps}', f'testsrc=s={SIZE}:r={fps}', f'color=gray:s={SIZE}:r={fps}',
            f'mandelbrot=s={SIZE}:r={fps}', f'smptehdbars=s={SIZE}:r={fps}']


# The sound for a clip as a lavfi source description. Inputs: list of (start, end) silent spans in seconds, length in
# seconds and sample rate. Output: one text description. See the text below for why a formula is used.
def _sound_filter(silences, seconds, rate=48000):
    """A 440 Hz tone with digital silence over each (start, end) span, as a lavfi source. The expression is worked out
    for every sample, so the silences start and end on exact samples (a volume filter with `enable` is only exact to a
    block of 1,024 samples)."""
    # A sum of between() terms: between(t,a,b) is 1 inside a span; the sum is non-zero inside any span. With no spans the gate is '0'.
    gate = '+'.join(f'between(t,{a:.9f},{b:.9f})' for a, b in silences) or '0'
    # A 440 Hz sine at 0.3 amplitude, multiplied by 'not(gate)' which is 0 inside a silent span; d= sets the length.
    return f"aevalsrc=exprs='0.3*sin(2*PI*440*t)*not({gate})':s={rate}:d={seconds:.6f}"


# Builds one picture-and-sound clip. Inputs: folder, rate name, container (mkv uses FLAC sound, otherwise AAC), optional name.
# Output: (path, truth). The truth record holds picture numbers and exact times of cuts, black run, flash, fade and the
# silences, for tests to compare with what the detector finds. Side effects: runs FFmpeg, writes the clip, probes it.
def make_video(folder, rate='25', container='mkv', name=None):
    """Make one picture-and-sound clip. Returns (path, truth). The truth record has the picture numbers of the cuts,
    the black run, the flash and the fade, the silences in seconds, and the first picture of every run."""
    # The rate as FFmpeg text (a fraction string for 23.976 and 29.97).
    fps = RATES[rate]
    # The same rate as an exact Fraction.
    number = Fraction(fps)
    # Length of the clip in seconds: 1,400 pictures divided by the rate.
    seconds = float(FRAMES / number)
    # Silence over the black run, in seconds.
    black_span = _spans(rate, *BLACK_RUNS[0])
    # Three silences: over the black run, one at 8 to 10.5 s, and one ending 3.5 seconds before the end.
    silences = [black_span, (8.0, 10.5), (seconds - 6.0, seconds - 3.5)]
    # Output file name: given, or built from rate and container.
    path = Path(folder) / (name or f'clip-{rate}.{container}')
    # The clip is the tone first, then the pictures, so that both are of the same length.
    # The eight picture sources.
    sources = _sources(fps)
    # Start of the FFmpeg command: quiet, no keyboard input, overwrite.
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y']
    # Add every picture source as an input.
    for source in sources:
        # -f lavfi -i <text> reads a virtual source.
        command += ['-f', 'lavfi', '-i', source]
    # Then the sound source (input 8), the filter graph, and the mapping of the video [v] and the sound input.
    command += ['-f', 'lavfi', '-i', _sound_filter(silences, seconds), '-filter_complex', _video_graph(fps),
                '-map', '[v]', '-map', f'{len(sources)}:a', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '20',
                '-g', '50', '-bf', '0', '-pix_fmt', 'yuv420p', '-c:a', 'flac' if container == 'mkv' else 'aac',
                '-fps_mode', 'passthrough', path]
    # Run FFmpeg (raises if it fails).
    run(*command)
    # Verify the picture count and rising times before anything uses the clip.
    times = check(path)
    # The truth record: picture numbers, rate and silences.
    truth = {'rate': rate, 'fps': float(number), 'frames': FRAMES, 'cuts': CUTS, 'blackRuns': BLACK_RUNS,
             'flash': FLASH, 'fade': FADE, 'silences': silences, 'seconds': seconds,
             # Exact times (nanoseconds, as Matroska stores them) of each cut picture and the ends of the black run.
             'cutTimesNs': [round(times[index] * 1_000_000_000) for index in CUTS],
             'blackStartNs': round(times[BLACK_RUNS[0][0]] * 1_000_000_000),
             'blackEndNs': round(times[BLACK_RUNS[0][1] + 1] * 1_000_000_000)}
    # Return the file and its truth.
    return path, truth


# Builds a sound-only clip with two silences. Inputs: folder, codec (flac, mp3 or aac, where aac is saved as .m4a) and
# length in seconds. Output: (path, truth). Side effect: runs FFmpeg.
def make_sound(folder, codec='flac', seconds=30):
    """Make a sound-only clip: a tone with digital silence at 5 to 8 s and 15 to 18 s. Returns (path, truth)."""
    # File extension for each codec.
    extension = {'flac': 'flac', 'mp3': 'mp3', 'aac': 'm4a'}[codec]
    # Output path.
    path = Path(folder) / f'sound.{extension}'
    # Silent spans in seconds: 5-8 and 15-18.
    silences = [(5.0, 8.0), (15.0, 18.0)]
    # FFmpeg encoder options per codec (128 kbit/s for the lossy ones).
    encoder = {'flac': ['-c:a', 'flac'], 'mp3': ['-c:a', 'libmp3lame', '-b:a', '128k'],
               'aac': ['-c:a', 'aac', '-b:a', '128k']}[codec]
    # Run FFmpeg with the sound source at 44.1 kHz and the chosen encoder.
    run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', _sound_filter(silences, seconds, 44100),
        *encoder, path)
    # Return the file and its truth record.
    return path, {'silences': silences, 'seconds': seconds, 'codec': codec}


# Builds every clip the tests need. Input: folder (created if missing). Output: {name: (path, truth)}.
# Side effects: runs FFmpeg seven times.
def make_all(folder):
    """The whole set for the tests: {name: (path, truth)}. Four picture clips (25 fps MKV, 25 fps MP4, 23.976 fps MKV,
    29.97 fps MP4) and three sound-only clips (FLAC, MP3, M4A)."""
    # Make sure the folder is a Path.
    folder = Path(folder)
    # Create it, with parents, if it does not exist.
    folder.mkdir(parents=True, exist_ok=True)
    # Result dictionary.
    found = {}
    # Four picture clips: 25 fps MKV, 25 fps MP4, 23.976 fps MKV and 29.97 fps MP4.
    for rate, container in (('25', 'mkv'), ('25', 'mp4'), ('23.976', 'mkv'), ('29.97', 'mp4')):
        # Key such as '25-mkv'.
        found[f'{rate}-{container}'] = make_video(folder, rate, container, f'clip-{rate}-{container}.{container}')
    # Three sound-only clips.
    for codec in ('flac', 'mp3', 'aac'):
        # Key such as 'sound-flac'.
        found[f'sound-{codec}'] = make_sound(folder, codec)
    # Return the full set.
    return found


# One set per test process: building it takes a few seconds, so every test module shares it.
_shared = {}


# The shared set for every test in the process. Output: the dictionary from make_all, built on first use only.
# Side effect: makes a temporary folder that is deleted when Python exits.
def shared():
    """The whole set, made once per process in a scratch folder that is removed when the process ends."""
    # Build only once.
    if not _shared:
        # Imported here because only this function needs them.
        import atexit
        import tempfile
        # Temporary folder with a recognisable name.
        folder = tempfile.mkdtemp(prefix='suggest-fixtures-')
        # At exit delete the folder (shutil.rmtree(folder, True) ignores errors).
        atexit.register(shutil.rmtree, folder, True)
        # Fill the shared dictionary in place, so every importer sees the same object.
        _shared.update(make_all(folder))
    # Return it.
    return _shared
