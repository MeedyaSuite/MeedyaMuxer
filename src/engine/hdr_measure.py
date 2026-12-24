# Measure the brightness of an HDR10 video scene by scene, for HDR10+ and Dolby Vision 8.1 (the numbers and the bytes).
# Copyright © 2026 MWBM Partners. All rights reserved.

# What this file is for: HDR10 video has one fixed set of brightness numbers for the whole film. HDR10+ (SMPTE ST 2094-40)
# and Dolby Vision carry brightness numbers for every scene, which lets a television adapt scene by scene. When a file has
# no such data, MeedyaMuxer can measure the pictures itself and write the data. This file holds the arithmetic (histograms
# to the numbers the standard asks for), the byte layout of the HDR10+ message and the pipeline that feeds the pictures to
# the C program src/engine/hdr_measure.c, which does the per-pixel work.
# How it fits: src/engine/remux_helper.py calls measure() while staging an HDR video and then uses hdr10plus_json(),
# level1_shots() and t35_payload() to build the data it writes. src/engine/hdr_metadata.py holds the rules about when this
# is allowed and the sample editing that inserts the message.
# The numbers are MeedyaMuxer's own measurement. They are not the film-maker's data, and the Run Log says so.
# Useful references: SMPTE ST 2094-40 (https://ieeexplore.ieee.org/document/9097368), SMPTE ST 2084 (PQ,
# https://ieeexplore.ieee.org/document/7291452), ITU-T H.265 Annex D (SEI), ITU-T T.35 registered user data.
"""Scene brightness statistics, the HDR10+ message bytes and the measuring pipeline (standard library only)."""
# array: compact arrays of 64-bit counts (one histogram per scene is 4096 of them).
from array import array
# subprocess: starts FFmpeg and the C helper and the Dolby Vision tool.
import subprocess
# struct: reads the helper's binary records.
import struct
# tempfile: a scratch file for the programs' error text.
import tempfile
# time: how long the measuring took, for the Run Log.
import time
# Path: file paths.
from pathlib import Path

# The percentages (J) of the brightness distribution, in the order and with the values ST 2094-40 version 1 requires.
DISTRIBUTION_INDEX = [1, 5, 10, 25, 50, 75, 90, 95, 99]
# The percentage in hundredths used for each index; the standard says 99 means 99.98 (slots 5 and 10 are fixed values).
_MYRIADS = {1: 100, 25: 2500, 50: 5000, 75: 7500, 90: 9000, 95: 9500, 99: 9998}
# The two distribution values that are not measured: index 5 is always 0 and index 10 is always 255 (ST 2094-40 8.5.4).
FIXED_VALUES = {5: 0, 10: 255}
# A scene shorter than this many pictures is joined to the scene before it (it is a flash or a cut-detection false alarm).
MIN_SCENE_PICTURES = 12
# The largest value the HDR10+ fields hold, in units of 0.1 nit (10 000 nits).
LIMIT = 100000
# The ITU-T T.35 start of an HDR10+ message: country code 0xB5, provider 0x003C, oriented code 0x0001, application 4, version 1.
T35_START = b'\xb5\x00\x3c\x00\x01\x04\x01'
# Record tags written by the C helper.
_PROGRESS, _SCENE, _END = 1, 2, 3
# Number of histogram bins (12-bit codes).
BINS = 4096


# The PQ (SMPTE ST 2084) curve: the brightness in units of 0.1 nit for each of the 4096 12-bit codes, rounded to whole numbers.
# Input: none. Output: a list of 4096 integers rising from 0 (code 0) to 100000 (code 4095, 10 000 nits).
def pq_table():
    """The 0.1-nit value of every 12-bit PQ code."""
    # The constants of ST 2084.
    m1, m2, c1, c2, c3 = 2610 / 16384, 2523 / 32, 3424 / 4096, 2413 / 128, 2392 / 128
    # One entry per code.
    table = []
    for code in range(BINS):
        # The code as a fraction of full scale, raised to 1/m2.
        power = (code / 4095) ** (1 / m2)
        # The inverse PQ curve gives the brightness as a fraction of 10 000 nits.
        light = (max(power - c1, 0) / (c2 - c3 * power)) ** (1 / m1)
        # Units of 0.1 nit, rounded, never above the limit.
        table.append(min(LIMIT, round(light * LIMIT)))
    return table


# The number of the bin that holds the percentile of a histogram: the smallest bin such that at least ceil(total * P / 10000)
# values lie at or below it (ST 2094-40 8.5.2: "the ceil(n x J / 100)th element of the sorted list").
# Input: histogram (counts per bin), total (sum of the counts), myriad (the percentage in hundredths, for example 9998 for 99.98).
# Output: the bin number. Raises ValueError for an empty histogram.
def percentile(histogram, total, myriad):
    """Bin of the ceil(total x myriad / 10000)-th smallest value."""
    # Nothing counted: no percentile exists.
    if total <= 0:
        raise ValueError('There are no pixels to measure.')
    # The rank to reach, rounded up with whole-number arithmetic so no floating point error can move it.
    wanted = -(-total * myriad // 10000)
    # At least the first value.
    wanted = max(1, wanted)
    # Walk up the bins until the running count reaches the rank.
    running = 0
    for number, count in enumerate(histogram):
        running += count
        if running >= wanted:
            return number
    # Cannot happen when total is the sum of the counts; guards a wrong total.
    raise ValueError('The histogram holds fewer pixels than its total.')


# The brightness statistics of one scene.
# Input: scene (dict with histogram, max_codes (three 12-bit codes), min_code, max_code, half_sum, half_count), table (values per
# code; the PQ table when None). Output: {'luminance': the HDR10+ LuminanceParameters, 'level1': {'min_pq', 'max_pq', 'avg_pq'}}.
def scene_statistics(scene, table=None):
    """The HDR10+ numbers (0.1-nit units) and the Dolby Vision Level 1 codes of a scene."""
    # The table that turns codes into units of 0.1 nit.
    table = table or pq_table()
    # The histogram and the number of pixels in it.
    histogram = scene['histogram']
    total = sum(histogram)
    # The measured percentiles, in the order of DISTRIBUTION_INDEX.
    values = []
    for index in DISTRIBUTION_INDEX:
        # Slots 5 and 10 are fixed; the others come from the histogram.
        if index in FIXED_VALUES:
            values.append(FIXED_VALUES[index])
        else:
            values.append(table[percentile(histogram, total, _MYRIADS[index])])
    # AverageRGB: the mean of the linear maxRGB values (not of the coded values), rounded to the nearest whole number.
    weighted = sum(table[code] * count for code, count in enumerate(histogram))
    average = (2 * weighted + total) // (2 * total)
    # Level 1 (Dolby Vision): the codes themselves, from the half-size picture.
    average_code = (2 * scene['half_sum'] + scene['half_count']) // (2 * scene['half_count'])
    return {'luminance': {'AverageRGB': average,
                          'LuminanceDistributions': {'DistributionIndex': list(DISTRIBUTION_INDEX), 'DistributionValues': values},
                          'MaxScl': [table[code] for code in scene['max_codes']]},
            'level1': {'min_pq': scene['min_code'], 'max_pq': scene['max_code'], 'avg_pq': average_code}}


# Join two neighbouring scenes into one (histograms add, maxima and minima combine).
# Input: first and second, scene dicts, first coming before second. Output: a new scene dict. Neither input is changed.
def _join(first, second):
    """The scene made by joining two neighbours."""
    return {'first': first['first'], 'pictures': first['pictures'] + second['pictures'],
            'histogram': array('Q', [a + b for a, b in zip(first['histogram'], second['histogram'])]),
            'max_codes': [max(a, b) for a, b in zip(first['max_codes'], second['max_codes'])],
            'min_code': min(first['min_code'], second['min_code']), 'max_code': max(first['max_code'], second['max_code']),
            'half_sum': first['half_sum'] + second['half_sum'], 'half_count': first['half_count'] + second['half_count']}


# Join every scene shorter than `minimum` pictures to the scene before it; a short first scene joins the scene after it.
# Input: scenes (list of scene dicts in picture order), minimum (pictures). Output: a new list; the inputs are not changed.
def merge_short(scenes, minimum=MIN_SCENE_PICTURES):
    """Remove scenes shorter than `minimum` pictures by joining them to a neighbour."""
    merged = []
    # A short scene at the start waits here until the next scene can take it.
    waiting = None
    for scene in scenes:
        # Something is waiting from the start: it joins this scene first.
        if waiting is not None:
            scene = _join(waiting, scene)
            waiting = None
        # A short scene joins the one before it, or waits when there is none.
        if scene['pictures'] < minimum:
            if merged:
                merged[-1] = _join(merged[-1], scene)
            else:
                waiting = scene
        else:
            merged.append(scene)
    # Everything was short (or the film is): keep what there is as one scene.
    if waiting is not None:
        merged.append(waiting)
    return merged


# Check that the numbers of a scene are inside what the standard allows and agree with each other; raises ValueError otherwise.
# Input: stats (the result of scene_statistics). Output: none. This is a guard against a measuring fault, not a data check.
def check_bounds(stats):
    """Raise ValueError when a scene's numbers are impossible."""
    luminance, level1 = stats['luminance'], stats['level1']
    values = luminance['LuminanceDistributions']['DistributionValues']
    # Everything fits the 17-bit fields.
    for number in (*luminance['MaxScl'], luminance['AverageRGB'], *values):
        if not 0 <= number <= LIMIT:
            raise ValueError(f'A measured value ({number}) is outside the range HDR10+ allows.')
    # The measured percentiles (all but the two fixed slots) never fall as the percentage rises.
    measured = [value for index, value in zip(DISTRIBUTION_INDEX, values) if index not in FIXED_VALUES]
    if any(later < earlier for earlier, later in zip(measured, measured[1:])):
        raise ValueError('The measured brightness percentiles are not in order.')
    # Nothing is brighter than the brightest pixel of the scene, and the average cannot exceed it.
    peak = max(luminance['MaxScl'])
    if measured[-1] > peak or luminance['AverageRGB'] > peak:
        raise ValueError('A measured brightness is above the scene maximum.')
    # Dolby Vision Level 1: 12-bit codes, minimum below average below maximum.
    if not 0 <= level1['min_pq'] <= level1['avg_pq'] <= level1['max_pq'] <= 4095:
        raise ValueError('The measured Dolby Vision Level 1 values are not in order.')


# The HDR10+ JSON (the format of hdr10plus_tool) for scenes, with one entry for every picture in display order.
# Input: scenes (list of scene dicts, in picture order, covering every picture exactly once), stats (the matching list of
# scene_statistics results). Output: a dict ready for json.dumps.
def hdr10plus_json(scenes, stats):
    """HDR10+ JSON (profile A, no tone-mapping curve) for the measured scenes."""
    info, first_frames, lengths = [], [], []
    for scene_id, (scene, found) in enumerate(zip(scenes, stats)):
        first_frames.append(scene['first'])
        lengths.append(scene['pictures'])
        # One entry per picture of the scene, all carrying the scene's numbers.
        for k in range(scene['pictures']):
            info.append({'LuminanceParameters': found['luminance'], 'NumberOfWindows': 1,
                         'TargetedSystemDisplayMaximumLuminance': 0, 'SceneFrameIndex': k, 'SceneId': scene_id,
                         'SequenceFrameIndex': scene['first'] + k})
    return {'JSONInfo': {'HDR10plusProfile': 'A', 'Version': '1.0'}, 'SceneInfo': info,
            'SceneInfoSummary': {'SceneFirstFrameIndex': first_frames, 'SceneFrameNumbers': lengths},
            'ToolInfo': {'Tool': 'MeedyaMuxer', 'Version': '0'}}


# The shots of a dovi_tool generator configuration (one per scene, with Dolby Vision Level 1 measured numbers).
# Input: scenes, stats as for hdr10plus_json. Output: a list of shot dicts for the "shots" key of the generator JSON.
def level1_shots(scenes, stats):
    """One dovi_tool shot per scene with its own Level 1 values."""
    return [{'start': scene['first'], 'duration': scene['pictures'], 'metadata_blocks': [{'Level1': dict(found['level1'])}]}
            for scene, found in zip(scenes, stats)]


# The bytes of one HDR10+ message (the ITU-T T.35 payload of an SEI message, ST 2094-40 application 4 version 1, profile A):
# country code, provider codes and application fields, one window, no target display, MaxSCL, average, nine percentiles,
# no bright-pixel fraction, no mastering display or tone-mapping curve or colour saturation data. It is 49 bytes.
# Input: luminance (the LuminanceParameters dict of scene_statistics). Output: bytes.
def t35_payload(luminance):
    """The 49 payload bytes of an HDR10+ message for one scene."""
    # The bits are collected as one big number and a bit count, then written out left-aligned.
    bits, length = 0, 0

    # Append `size` bits holding `value` to the end of the message. Raises ValueError if the value does not fit.
    def put(value, size):
        nonlocal bits, length
        if not 0 <= value < (1 << size):
            raise ValueError(f'The value {value} does not fit {size} bits.')
        bits = (bits << size) | value
        length += size

    # The fixed start: country code, provider code, oriented code, application id and version (56 bits).
    for byte in T35_START:
        put(byte, 8)
    # Windows: one (the number is stored as a 2-bit field), then the target display maximum (27 bits) and its flag (1 bit).
    put(1, 2)
    put(0, 27)
    put(0, 1)
    # MaxSCL for red, green and blue, then the average, 17 bits each.
    for number in luminance['MaxScl']:
        put(number, 17)
    put(luminance['AverageRGB'], 17)
    # The distribution: the count (4 bits), then each percentage (7 bits) and value (17 bits).
    distribution = luminance['LuminanceDistributions']
    put(len(distribution['DistributionIndex']), 4)
    for index, value in zip(distribution['DistributionIndex'], distribution['DistributionValues']):
        put(index, 7)
        put(value, 17)
    # Fraction of bright pixels (10 bits, zero), the mastering display flag, the tone-mapping flag and the saturation flag.
    put(0, 10)
    put(0, 1)
    put(0, 1)
    put(0, 1)
    # Pad to a whole byte with zero bits on the right.
    padding = -length % 8
    return (bits << padding).to_bytes((length + padding) // 8, 'big')


# Stop a program if it is still running and wait for it, so no process is left behind however the caller ends (a stop request is
# not an Exception, so callers use this in a `finally`). Input: processes (Popen objects). Output: none.
def _end_all(processes):
    """Kill and reap every process that is still running."""
    for process in processes:
        # Still running: kill it.
        if process.poll() is None:
            process.kill()
        # Reap it so it does not stay as a zombie, and close our end of its output pipe.
        process.wait()
        if process.stdout is not None and not process.stdout.closed:
            process.stdout.close()


# The first line of a program's saved error text, for a short message.
def _last_error(errors):
    """The error text of a finished program, as one short line."""
    errors.seek(0)
    lines = [line.strip() for line in errors.read().splitlines() if line.strip()]
    return lines[-1] if lines else 'no error text'


# Read exactly `size` bytes from a stream; raises RuntimeError if it ends early.
def _read_exact(stream, size):
    """Read `size` bytes or fail."""
    data = stream.read(size)
    if len(data) != size:
        raise RuntimeError('The measuring program stopped before it finished.')
    return data


# One measuring pass: FFmpeg decodes the video to raw pictures, the helper reads them and writes scene records.
# Input: helper (program), ffmpeg (program), source (an MP4 with the one video), width, height, limited (True for limited range),
# cuts_file (text file of scene starts, or None to detect), hardware (try Apple's decoder), count (expected pictures),
# on_progress (callback taking 0 to 1, or None). Output: (list of scene dicts, total pictures). Raises RuntimeError when either
# program fails or the picture count is not `count`. A stop request passes through and both programs are ended.
def _pass(helper, ffmpeg, source, width, height, limited, cuts_file, hardware, count, on_progress):
    """Run FFmpeg and the helper once and read the scene records."""
    decode = [str(ffmpeg), '-v', 'error', '-nostdin']
    # Apple's hardware decoder when asked.
    if hardware:
        decode += ['-hwaccel', 'videotoolbox']
    # Ignore edit lists so the pictures come out exactly as stored; no rotation; one output picture per input picture.
    decode += ['-ignore_editlist', '1', '-noautorotate', '-i', str(source), '-map', '0:v:0', '-fps_mode', 'passthrough',
               '-pix_fmt', 'p010le', '-f', 'rawvideo', '-']
    measure_command = [str(helper), str(width), str(height), 'limited' if limited else 'full']
    if cuts_file is not None:
        measure_command.append(str(cuts_file))
    scenes, total = [], None
    # The programs' error text goes to temporary files so a full pipe can never stall them.
    with tempfile.TemporaryFile(mode='w+t') as decode_errors, tempfile.TemporaryFile(mode='w+t') as measure_errors:
        upstream = subprocess.Popen(decode, stdout=subprocess.PIPE, stderr=decode_errors)
        try:
            downstream = subprocess.Popen(measure_command, stdin=upstream.stdout, stdout=subprocess.PIPE, stderr=measure_errors)
        except BaseException:
            _end_all([upstream])
            raise
        # Our copy of the pipe is closed so the helper sees the end of the pictures when FFmpeg finishes.
        upstream.stdout.close()
        try:
            # Read records until the end record or the end of the data.
            while True:
                header = downstream.stdout.read(8)
                if len(header) < 8:
                    break
                tag, value = struct.unpack('<II', header)
                if tag == _PROGRESS:
                    # How far through, as a fraction of the pictures expected.
                    if on_progress and count:
                        on_progress(min(1.0, value / count))
                elif tag == _SCENE:
                    first, pictures = struct.unpack('<QQ', _read_exact(downstream.stdout, 16))
                    histogram = array('Q')
                    histogram.frombytes(_read_exact(downstream.stdout, BINS * 8))
                    max_r, max_g, max_b, low, high = struct.unpack('<5I', _read_exact(downstream.stdout, 20))
                    half_sum, half_count = struct.unpack('<QQ', _read_exact(downstream.stdout, 16))
                    scenes.append({'first': first, 'pictures': pictures, 'histogram': histogram, 'max_codes': [max_r, max_g, max_b],
                                   'min_code': low, 'max_code': high, 'half_sum': half_sum, 'half_count': half_count})
                elif tag == _END:
                    total = value
                    break
            # The end record has been read; wait for both programs and look at how they ended.
            status_measure = downstream.wait()
            status_decode = upstream.wait()
        finally:
            # A stop request or any error: no program may be left running.
            _end_all([downstream, upstream])
        if status_measure:
            raise RuntimeError(f'The brightness measuring program failed: {_last_error(measure_errors)}')
        if status_decode:
            raise RuntimeError(f'FFmpeg could not decode the video for measuring: {_last_error(decode_errors)}')
    if total is None:
        raise RuntimeError('The brightness measuring program did not report the end of the video.')
    if total != count:
        raise RuntimeError(f'The video gave {total} pictures for measuring, but it has {count}.')
    return scenes, total


# Compile hdr_measure.c into a program with Apple's clang (plain C, only the maths library). Input: source (the .c file),
# program (where to put it). Output: the program path. Raises subprocess.CalledProcessError when clang fails.
def compile_helper(source, program):
    """Compile the measuring program."""
    subprocess.run(['/usr/bin/xcrun', 'clang', '-O2', str(source), '-o', str(program), '-lm'], check=True, capture_output=True, timeout=600)
    return Path(program)


# Keeps only the scene starts that leave a real scene before the next one: picture 0 always, then each start that is at least
# `minimum` pictures after the last one kept, and no start that would leave a last scene shorter than `minimum`.
# Input: starts (picture numbers), count (pictures in the video), minimum. Output: a sorted list starting with 0.
def thin_cuts(starts, count, minimum=MIN_SCENE_PICTURES):
    """Scene starts without the ones that would make a too-short scene."""
    kept = [0]
    for number in sorted({n for n in starts if 0 < n < count}):
        # Far enough from the last start kept.
        if number - kept[-1] >= minimum:
            kept.append(number)
    # A short last scene is dropped by removing its start (it then belongs to the scene before).
    if len(kept) > 1 and count - kept[-1] < minimum:
        kept.pop()
    return kept


# The scene starts of a video that already has Dolby Vision: the pictures where the film-maker's data starts a new scene.
# Input: dovi_tool and ffmpeg (programs), source (MP4 with the one video), folder (a scratch folder), count (pictures).
# Output: a sorted list of picture numbers (display order, starting with 0), or None when the data gives fewer than two scenes or
# cannot be read. A stop request passes through and every program is ended.
def cuts_from_rpu(dovi_tool, ffmpeg, source, folder, count):
    """The scene starts from the source's own Dolby Vision data, or None."""
    rpu, scenes = Path(folder) / 'source-rpu.bin', Path(folder) / 'source-scenes.txt'
    try:
        with tempfile.TemporaryFile(mode='w+t') as errors:
            # FFmpeg copies the video out as a raw HEVC stream; dovi_tool reads it from the pipe and writes the RPU file.
            upstream = subprocess.Popen([str(ffmpeg), '-v', 'error', '-nostdin', '-i', str(source), '-map', '0:v:0', '-c:v', 'copy',
                                         '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'], stdout=subprocess.PIPE, stderr=errors)
            try:
                downstream = subprocess.Popen([str(dovi_tool), 'extract-rpu', '-i', '-', '-o', str(rpu)], stdin=upstream.stdout,
                                              stdout=subprocess.DEVNULL, stderr=errors)
            except BaseException:
                _end_all([upstream])
                raise
            upstream.stdout.close()
            try:
                status = downstream.wait()
                upstream.wait()
            finally:
                _end_all([downstream, upstream])
            if status:
                return None
        # The scene starts come out of the RPU file as a list of picture numbers.
        done = subprocess.run([str(dovi_tool), 'export', '-i', str(rpu), '-d', f'scenes={scenes}'], capture_output=True, text=True)
        if done.returncode or not scenes.exists():
            return None
        starts = sorted({int(word) for word in scenes.read_text().split() if word.isdigit()})
    except OSError:
        return None
    # A file that flags scene starts more often than one every MIN_SCENE_PICTURES pictures does not mark real scenes (some copy one
    # data unit into every picture): its flags are not used and the caller detects the cuts instead.
    if len([number for number in starts if 0 < number < count]) > count // MIN_SCENE_PICTURES:
        return None
    # Only the pictures inside the video count; picture 0 always starts a scene. Starts closer together than a real scene are dropped.
    starts = thin_cuts(starts, count)
    # A single scene is no better than the whole film: the caller detects the cuts instead.
    return starts if len(starts) >= 2 else None


# Measure the brightness of every scene of an HDR10 video.
# Input: helper (compiled hdr_measure), ffmpeg (program), source (MP4 holding the one video), width, height, count (pictures),
# limited (True unless the video says it uses the full range), cuts (sorted list of scene starts, or None to detect them),
# folder (scratch folder, for the cuts file), on_progress (callback taking 0 to 1, or None), report (message callback or None).
# Output: dict {'scenes': merged scene dicts, 'stats': scene_statistics for each, 'pictures': count, 'decode': 'hardware' or
# 'software', 'seconds': time taken, 'cuts': 'source' or 'detected', 'raw_scenes': how many before short ones were joined,
# 'brightest': highest MaxSCL in nits}. Raises RuntimeError on a decoding or counting fault. A stop request passes through.
def measure(helper, ffmpeg, source, width, height, count, limited=True, cuts=None, folder=None, on_progress=None, report=None):
    """Measure every scene of the video and return the statistics."""
    started = time.monotonic()
    cuts_file = None
    # The scene starts from the source's own data are handed to the program as a text file.
    if cuts is not None:
        cuts_file = Path(folder) / 'scene-starts.txt'
        cuts_file.write_text('\n'.join(str(number) for number in cuts) + '\n')
    # Hardware decoding first; any fault in it means one more try with FFmpeg's own software decoder.
    decode = 'hardware'
    try:
        scenes, _ = _pass(helper, ffmpeg, source, width, height, limited, cuts_file, True, count, on_progress)
    except RuntimeError as error:
        # Say why, then use software decoding (a stop request is not a RuntimeError and passes).
        if report:
            report(f'Apple hardware decoding could not be used for measuring ({error}); using software decoding.')
        decode = 'software'
        scenes, _ = _pass(helper, ffmpeg, source, width, height, limited, cuts_file, False, count, on_progress)
    raw = len(scenes)
    # Detected cuts are tidied: very short scenes join their neighbour. The film-maker's own scenes are left as they are.
    if cuts is None:
        scenes = merge_short(scenes)
    table = pq_table()
    stats = [scene_statistics(scene, table) for scene in scenes]
    for found in stats:
        check_bounds(found)
    return {'scenes': scenes, 'stats': stats, 'pictures': count, 'decode': decode, 'seconds': time.monotonic() - started,
            'cuts': 'source' if cuts is not None else 'detected', 'raw_scenes': raw,
            'brightest': max(max(found['luminance']['MaxScl']) for found in stats) / 10}
