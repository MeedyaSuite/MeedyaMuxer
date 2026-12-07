# Measure a whole media file for the Properties tab, without playing or changing it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Whole-file figures that a report based on the start of a file cannot show.

Three levels, each printed as soon as it is ready:
  scan      reads the packet table and Dolby frame headers. Nothing is decoded.
  loudness  decodes the audio.
  picture   decodes the video.
"""
from array import array
from collections import Counter
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import ffmpeg_choice

WINDOWS = (1, 10)
# The same order the remux worker uses, so both use the same FFmpeg.
TOOL_DIRECTORIES = ('/opt/homebrew/opt/ffmpeg-full/bin', '/usr/local/opt/ffmpeg-full/bin', '/opt/homebrew/bin',
                    '/usr/local/bin', '/usr/bin', '/opt/homebrew/opt/ffmpeg/bin', '/usr/local/opt/ffmpeg/bin')
# Enough of a Dolby frame to hold its header, including the optional extra header data.
HEADER_BYTES = 128
# Exit status when a report was produced but part of it could not be measured.
INCOMPLETE = 3
children = []


class Recorder:
    """The numbers behind the text lines, kept as facts for the Properties view (#349 package P3).

    One function works a figure out; `line` writes it as a text line and records it as a fact in the same step, so the
    two can never disagree. A fact is {id, label, value, number?, exact?, level}; `target` is the FFprobe stream index the
    figure belongs to, or 'file'; `group` is the heading it is shown under."""

    def __init__(self):
        self.target, self.group, self.sections, self.spans = 'file', 'Measured across the whole file', {}, []

    def reset(self):
        self.target, self.group, self.sections, self.spans = 'file', 'Measured across the whole file', {}, []

    def add(self, fact_id, label, value, number=None, exact=None, level='standard'):
        fact = {'id': fact_id, 'label': label, 'value': str(value), 'level': level}
        if number is not None and math.isfinite(number):
            fact['number'] = round(number, 6)
        if exact:
            fact['exact'] = exact
        self.sections.setdefault((self.target, self.group), []).append(fact)

    def document(self, stage):
        return {'stage': stage, 'sections': [{'streamIndex': target, 'group': group, 'facts': facts}
                                              for (target, group), facts in self.sections.items()]}


RECORD = Recorder()


def report_line(label, value, fact_id=None, number=None, exact=None, level='standard', note=''):
    """One report line, padded as before, and the same figure recorded as a fact."""
    if fact_id:
        RECORD.add(fact_id, label, value, number, exact, level)
    return f'  {label}'.ljust(31) + f': {value}{note}'


def find(name):
    # A folder named by MEEDYA_FFMPEG_DIR comes first (D-200), the same as in the remux worker.
    chosen = ffmpeg_choice.override_directory() if name in ffmpeg_choice.PROGRAMS else None
    tool_order = ((chosen,) if chosen else ()) + TOOL_DIRECTORIES
    path = next((candidate for candidate in (f'{folder}/{name}' for folder in tool_order)
                 if os.access(candidate, os.X_OK)), None) or shutil.which(name)
    if not path:
        raise RuntimeError(f'{name} is not installed. Use Set Up Tools first.')
    return path


# Start a tool and remember it, so that stopping the analysis also stops the tool.
def start(command, **options):
    process = subprocess.Popen(command, **options)
    children.append(process)
    return process


def finish(process, errors):
    status = process.wait()
    children.remove(process)
    if status:
        errors.seek(0)
        text = errors.read()
        text = text.decode(errors='replace') if isinstance(text, bytes) else text
        raise RuntimeError((text.strip().splitlines() or [f'The tool stopped with status {status}.'])[-1])


def stop(*_):
    for process in children:
        process.terminate()
    raise SystemExit(130)


# If the app disappears without stopping us, do not leave tools decoding on their own.
def stop_when_orphaned(parent):
    while os.getppid() == parent:
        time.sleep(2)
    for process in list(children):
        process.terminate()
    os._exit(130)


def clock(seconds):
    whole = int(round(abs(seconds) * 1000))
    sign = '-' if seconds < 0 and whole else ''
    return f'{sign}{whole // 3_600_000}:{whole // 60_000 % 60:02}:{whole // 1000 % 60:02}.{whole % 1000:03}'


def rate(bits_per_second):
    return f'{bits_per_second / 1000:,.0f} kb/s'


def probe(path):
    result = subprocess.run((find('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path),
                            text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'The file could not be read.')
    return json.loads(result.stdout)


def title(stream, number):
    tags = {key.lower(): value for key, value in stream.get('tags', {}).items()}
    parts = [f'{stream["codec_type"].title()} track {number} (stream {stream["index"] + 1})',
             stream.get('codec_name', 'unknown'), tags.get('language'), tags.get('title')]
    return ' · '.join(part for part in parts if part)


class Packets:
    """One stream's packet table, held in flat arrays: a long film has millions of audio packets."""

    def __init__(self):
        self.times, self.shown_times, self.durations = array('d'), array('d'), array('d')
        self.sizes, self.keys = array('q'), bytearray()

    def add(self, dts, pts, size, key, duration):
        missing = math.nan
        self.times.append(dts if dts is not None else pts if pts is not None else missing)
        self.shown_times.append(pts if pts is not None else dts if dts is not None else missing)
        self.durations.append(duration)
        self.sizes.append(size)
        self.keys.append(key)

    def __len__(self):
        return len(self.sizes)


class Again:
    """A sequence that is rebuilt each time it is read, so it never has to be stored."""

    def __init__(self, make):
        self.make = make

    def __iter__(self):
        return self.make()


# (time, size, duration) of every packet that has a time.
def timed_packets(packets):
    return Again(lambda: (entry for entry in zip(packets.times, packets.sizes, packets.durations)
                          if not math.isnan(entry[0])))


# (presentation time, duration) in presentation order. Only reordered video needs sorting.
def shown_packets(packets):
    def pairs():
        return (pair for pair in zip(packets.shown_times, packets.durations) if not math.isnan(pair[0]))

    previous = -math.inf
    for when, _ in pairs():
        if when < previous:
            return sorted(pairs())
        previous = when
    return Again(pairs)


# Collect time, size, key flag and duration for every packet.
def read_packets(path, report_progress=lambda seconds: None):
    command = (find('ffprobe'), '-v', 'error', '-show_packets', '-show_entries',
               'packet=stream_index,pts_time,dts_time,duration_time,size,flags', '-of', 'compact=p=0', path)
    packets, count = {}, 0
    with tempfile.TemporaryFile() as errors:
        process = start(command, stdout=subprocess.PIPE, stderr=errors, text=True)
        for line in process.stdout:
            fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
            if 'stream_index' not in fields or 'size' not in fields:
                continue

            def number(name):
                value = fields.get(name)
                return None if value in (None, 'N/A') else float(value)

            pts, dts = number('pts_time'), number('dts_time')
            index = int(fields['stream_index'])
            if index not in packets:
                packets[index] = Packets()
            packets[index].add(dts, pts, int(fields['size']), 'K' in fields.get('flags', ''),
                               number('duration_time') or 0.0)
            count += 1
            if count % 20000 == 0 and (pts or dts):
                report_progress(pts or dts)
        finish(process, errors)
    return packets


# Bits per second in each complete stretch of the given length, counted from the first packet.
# The returned times are file times, so they can be compared with the other times in the report.
def window_rates(timed, length):
    """timed: (time, size, duration), readable twice. The part-filled stretch at the end is left out."""
    origin, end = math.inf, -math.inf
    for when, _, duration in timed:
        origin, end = min(origin, when), max(end, when + duration)
    if origin == math.inf:
        return []
    complete = int((end - origin) / length + 0.001)
    totals = [0] * complete
    for when, size, _ in timed:
        slot = int((when - origin) / length)
        if slot < complete:
            totals[slot] += size * 8
    return [(total / length, origin + slot * length) for slot, total in enumerate(totals)]


def bit_rate_lines(timed):
    origin, end, size = math.inf, -math.inf, 0
    for when, bytes_used, duration in timed:
        origin, end, size = min(origin, when), max(end, when + duration), size + bytes_used
    lines = []
    if end > origin:
        lines.append(report_line('Average bit rate', rate(size * 8 / (end - origin)), 'scan.average_bitrate', size * 8 / (end - origin),
                          f'{size * 8 / (end - origin):,.0f} bit/s'))
    for length in WINDOWS:
        found = window_rates(timed, length)
        if not found:
            lines.append(f'  Min/max over {length} s'.ljust(31) + ': the track is shorter than that')
            continue
        low, high = min(found), max(found)
        lines.append(report_line(f'Minimum bit rate ({length} s)', f'{rate(low[0])} at {clock(low[1])}',
                          f'scan.min_bitrate_{length}s', low[0], f'{low[0]:,.0f} bit/s'))
        lines.append(report_line(f'Maximum bit rate ({length} s)', f'{rate(high[0])} at {clock(high[1])}',
                          f'scan.max_bitrate_{length}s', high[0], f'{high[0]:,.0f} bit/s'))
    return lines


def pairs_in(sequence):
    """Each item with the one that follows it."""
    iterator = iter(sequence)
    previous = next(iterator, None)
    for item in iterator:
        yield previous, item
        previous = item


# Find places where one packet does not follow on from the one before it.
def timing_breaks(shown):
    """shown: (presentation time, duration), in presentation order, readable twice."""
    steps = Counter(round(b[0] - a[0], 6) for a, b in pairs_in(shown))
    if not steps:
        return [], [], 0
    middle, passed = sum(steps.values()) // 2, 0
    for typical in sorted(steps):
        passed += steps[typical]
        if passed > middle:
            break
    gaps, overlaps = [], []
    for (when, duration), (following, _) in pairs_in(shown):
        expected = when + (duration or typical)
        if following - expected > max(typical * 0.5, 0.005):
            gaps.append((when, following - expected))
        elif expected - following > max(typical * 0.5, 0.005):
            overlaps.append((when, expected - following))
    return gaps, overlaps, typical


def break_line(label, found, fact_id=None):
    if not found:
        return report_line(label, 'none', fact_id, 0)
    worst = max(found, key=lambda item: item[1])
    return report_line(label, f'{len(found)}, largest {worst[1] * 1000:.0f} ms at {clock(worst[0])}', fact_id, len(found))


# Picture subtitles come as "display sets": one packet each in MKV, one per segment in MPEG-TS and .sup.
def display_sets(packets):
    """(time, total size) of each set. Packets less than 1 ms apart belong to the same set."""
    start_time, previous, size = None, None, 0
    for when, bytes_used in zip(packets.shown_times, packets.sizes):
        if math.isnan(when):
            when = previous or 0.0
        if previous is not None and abs(when - previous) >= 0.001:
            yield start_time, size
            start_time, size = when, 0
        if start_time is None:
            start_time = when
        previous, size = when, size + bytes_used
    if previous is not None:
        yield start_time, size


# A picture caption is on screen from the first set that draws something until a short set clears it.
def picture_subtitle_lines(packets):
    captions, updates, on_screen, since = 0, 0, 0.0, None
    for when, size in display_sets(packets):
        if size > 64:
            if since is None:
                captions, since = captions + 1, when
            else:
                updates += 1
        elif since is not None:
            on_screen, since = on_screen + when - since, None
    lines = [report_line('Subtitle events', f'{captions:,}', 'scan.subtitle_events', captions)]
    if updates:
        lines.append(f'  Changes while on screen      : {updates:,} (fades, or a caption replacing another)')
    shown = clock(on_screen) if on_screen > 0 else 'not recorded in the file'
    if since is not None and on_screen > 0:
        shown += ' (the last caption has no end time)'
    return lines + [report_line('Time on screen', shown, 'scan.time_on_screen', on_screen if on_screen > 0 else None)]


# Count captions and the time they are on screen.
def subtitle_lines(codec, packets):
    if codec == 'hdmv_pgs_subtitle':
        return picture_subtitle_lines(packets)
    cues, on_screen, unknown = 0, 0.0, False
    for size, duration in zip(packets.sizes, packets.durations):
        # An empty text caption is 2 bytes.
        if size <= 2:
            continue
        cues += 1
        if duration > 0:
            on_screen += duration
        else:
            unknown = True
    return [report_line('Subtitle events', f'{cues:,}', 'scan.subtitle_events', cues),
            report_line('Time on screen', (clock(on_screen) + (' (some captions have no end time)' if unknown else '')
                                    if on_screen else 'not recorded in the file'), 'scan.time_on_screen',
                 on_screen if on_screen else None)]


def structure_lines(stream, packets, total_bytes):
    kind = stream['codec_type']
    size = sum(packets.sizes)
    shown = shown_packets(packets)
    count, first, last, final = 0, None, -math.inf, None
    for when, duration in shown:
        count, first, final = count + 1, when if first is None else first, when
        last = max(last, when + duration)
    lines = [report_line('Stream size', f'{size:,} bytes ({size * 100 / max(total_bytes, 1):.2f}% of the file)', 'scan.stream_size',
                  size, f'{size:,} bytes')]
    if not count:
        return lines
    lines.append(report_line('Starts / ends', f'{clock(first)} / {clock(last)}', 'scan.span', last - first))
    RECORD.spans.append(last - first)
    if kind == 'subtitle':
        return lines + subtitle_lines(stream.get('codec_name'), packets)
    lines.append(report_line('Pictures' if kind == 'video' else 'Audio packets', f'{len(packets):,}', 'scan.packets', len(packets)))
    lines.append(report_line('Smallest / largest packet', f'{min(packets.sizes):,} / {max(packets.sizes):,} bytes', 'scan.packet_sizes',
                      max(packets.sizes)))
    gaps, overlaps, typical = timing_breaks(shown)
    if kind == 'video' and typical:
        steps = Counter(round(b[0] - a[0], 3) for a, b in pairs_in(shown))
        lines.append(report_line('Frame rate measured', f'{(count - 1) / (final - first):.3f} fps', 'scan.frame_rate',
                          (count - 1) / (final - first)))
        common = sum(number for step, number in steps.items() if abs(step - typical) <= 0.002)
        steady = common >= count * 0.999 - 1
        lines.append(report_line('Frame spacing', f'{"constant" if steady else "variable"}'
                          f' ({common * 100 / max(count - 1, 1):.2f}% at {typical * 1000:.2f} ms)',
                          'scan.frame_rate_variable', 0 if steady else 1))
        keys = sorted(when for when, key in zip(packets.shown_times, packets.keys) if key and not math.isnan(when))
        lines.append(report_line('Keyframes', f'{len(keys):,}', 'scan.keyframes', len(keys)))
        if len(keys) > 1:
            distances = [b - a for a, b in zip(keys, keys[1:])]
            longest = max(range(len(distances)), key=distances.__getitem__)
            lines.append(report_line('Keyframe spacing', f'average {sum(distances) / len(distances):.2f} s, '
                              f'longest {distances[longest]:.2f} s at {clock(keys[longest])}',
                              'scan.keyframe_spacing_max', distances[longest]))
    lines.append(break_line('Timing gaps', gaps, 'scan.timing_gaps'))
    lines.append(break_line('Timing overlaps', overlaps, 'scan.timing_overlaps'))
    return lines


class Bits:
    def __init__(self, data):
        self.value, self.length, self.position = int.from_bytes(data, 'big'), len(data) * 8, 0

    def take(self, count):
        self.position += count
        if self.position > self.length:
            raise ValueError('The frame is too short.')
        return self.value >> (self.length - self.position) & ((1 << count) - 1)


# Heavy compression word (compr) in decibels, ATSC A/52 section 7.7.2.
def compr_decibels(word):
    shift = word >> 4
    shift -= 16 if shift > 7 else 0
    return (shift + 1) * 20 * math.log10(2) + 20 * math.log10((16 + (word & 15)) / 32)


# Dynamic range word (dynrng) in decibels, ATSC A/52 section 7.7.1.
def dynrng_decibels(word):
    shift = word >> 5
    shift -= 8 if shift > 3 else 0
    return (shift + 1) * 20 * math.log10(2) + 20 * math.log10((32 + (word & 31)) / 64)


AC3_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640)
AC3_SAMPLE_RATES = (48000, 44100, 32000)
CHANNEL_MODES = ('1+1 (two mono)', '1/0', '2/0', '3/0', '2/1', '3/1', '2/2', '3/2')


def ac3_frame_size(code_rate, code_size):
    kilobits = AC3_RATES[code_size >> 1]
    if code_rate == 0:
        return kilobits * 4
    if code_rate == 2:
        return kilobits * 6
    return 2 * (320 * kilobits // 147 + (code_size & 1))


# Read one frame's settings. dynrng is read from the first of the frame's blocks.
def read_dolby_frame(data):
    """Return (settings, frame length), or None when this is not a frame start."""
    if len(data) < 8 or data[:2] != b'\x0b\x77':
        return None
    stream_id = data[5] >> 3
    bits = Bits(data[:HEADER_BYTES])
    bits.take(16)
    if stream_id > 10:
        kind, substream = bits.take(2), bits.take(3)
        length = (bits.take(11) + 1) * 2
        code_rate = bits.take(2)
        if code_rate == 3:
            sample_rate = (24000, 22050, 16000, None)[bits.take(2)]
            if sample_rate is None:
                return None
        else:
            sample_rate = AC3_SAMPLE_RATES[code_rate]
            bits.take(2)
        mode, lfe = bits.take(3), bits.take(1)
        bits.take(5)
        found = {'independent': kind != 1 and substream == 0, 'format': 'E-AC-3', 'rate': sample_rate,
                 'mode': mode, 'lfe': lfe, 'dialnorm': -(bits.take(5) or 31)}
        found['compr'] = compr_decibels(bits.take(8)) if bits.take(1) else None
        return found, length
    bits.take(16)
    code_rate, code_size = bits.take(2), bits.take(6)
    if code_rate == 3 or code_size >> 1 >= len(AC3_RATES):
        return None
    length = ac3_frame_size(code_rate, code_size)
    bits.take(8)
    mode = bits.take(3)
    if mode & 1 and mode != 1:
        bits.take(2)
    if mode & 4:
        bits.take(2)
    if mode == 2:
        bits.take(2)
    lfe = bits.take(1)
    found = {'independent': True, 'format': 'AC-3', 'rate': AC3_SAMPLE_RATES[code_rate], 'mode': mode, 'lfe': lfe,
             'kbps': AC3_RATES[code_size >> 1]}
    for suffix in ('', '2') if mode == 0 else ('',):
        found['dialnorm' + suffix] = -(bits.take(5) or 31)
        found['compr' + suffix] = compr_decibels(bits.take(8)) if bits.take(1) else None
        if bits.take(1):
            bits.take(8)
        if bits.take(1):
            bits.take(7)
    bits.take(2)
    # Two optional time codes, or the same number of mixing bits in the alternate syntax.
    for _ in range(2):
        if bits.take(1):
            bits.take(14)
    if bits.take(1):
        bits.take((bits.take(6) + 1) * 8)
    channels = (2, 1, 2, 3, 3, 4, 4, 5)[mode]
    bits.take(channels * 2)
    found['dynrng'] = dynrng_decibels(bits.take(8)) if bits.take(1) else None
    return found, length


def spread(values, frames):
    """Lowest, typical and highest of the values present, and how often they are present."""
    present = sorted(value for value in values if value is not None)
    if not present:
        return 'not present'
    return (f'lowest {present[0]:.2f} dB, typical {present[len(present) // 2]:.2f} dB, '
            f'highest {present[-1]:.2f} dB; present in {len(present) * 100 / frames:.1f}% of frames')


def dolby_report(frames, extensions=0, channels=None):
    """frames: (time, settings) for the independent frames, in order."""
    if not frames:
        return ['  Dolby frame settings         : none could be read']
    total = len(frames)
    RECORD.group = 'Dolby settings over time'
    lines = [report_line('Dolby frames read', f'{total:,}', 'scan.dolby_frames', total)]
    if extensions:
        lines.append(f'  Extension frames             : {extensions:,}. They add channels'
                     + (f' ({channels} in total)' if channels else '')
                     + '. The settings and format below describe the core only.')
    levels = Counter(found['dialnorm'] for _, found in frames)
    lines.append(report_line('Dialogue level (dialnorm)', ', '.join(
        f'{level} dB ({count * 100 / total:.1f}%)' for level, count in levels.most_common(4)), 'scan.dialnorm',
        levels.most_common(1)[0][0]))
    lines.append('  compr (heavy compression)    : ' + spread((f.get('compr') for _, f in frames), total))
    if any('dynrng' in found for _, found in frames):
        lines.append('  dynrng (first block)         : ' + spread((f.get('dynrng') for _, f in frames), total))
    else:
        lines.append('  dynrng                       : not read for Dolby Digital Plus')
    changes, previous = [], None
    for when, found in frames:
        shape = (found['format'], found['rate'], CHANNEL_MODES[found['mode']] + (' + LFE' if found['lfe'] else ''),
                 found.get('kbps'))
        if shape != previous:
            changes.append((when, shape))
            previous = shape

    def describe(shape):
        return f'{shape[0]} {shape[2]}, {shape[1]} Hz' + (f', {shape[3]} kb/s' if shape[3] else '')

    label = 'Core format at the start' if extensions else 'Format at the start'
    lines.append(f'  {label}'.ljust(31) + f': {describe(changes[0][1])}')
    lines.append(report_line('Format changes', f'{len(changes) - 1}', 'scan.format_changes', len(changes) - 1))
    for when, shape in changes[1:11]:
        lines.append(f'    from {clock(when)}: {describe(shape)}')
    if len(changes) > 11:
        lines.append(f'    and {len(changes) - 11} more')
    return lines


# Give each frame the file time of the packet it starts in, so late starts and gaps are kept.
class FrameClock:
    def __init__(self, packets):
        self.packets, self.number, self.before, self.within, self.elapsed = packets, 0, 0, 0.0, 0.0

    def at(self, offset, duration):
        """offset: where the frame starts in the copied stream. Frames must be given in order."""
        if self.packets is None:
            self.elapsed += duration
            return self.elapsed - duration
        while self.number + 1 < len(self.packets) and offset >= self.before + self.packets.sizes[self.number]:
            self.before += self.packets.sizes[self.number]
            self.number, self.within = self.number + 1, 0.0
        when = self.packets.shown_times[self.number]
        when = self.within + (0.0 if math.isnan(when) else when)
        self.within += duration
        return when


# Copy the compressed Dolby stream and read every frame header. Nothing is decoded.
def read_dolby_track(path, stream, packets=None, report_progress=lambda seconds: None):
    """Return the independent frames as (time, settings), and how many extension frames there were."""
    command = (find('ffmpeg'), '-v', 'error', '-nostdin', '-i', path, '-map', f'0:{stream["index"]}',
               '-c', 'copy', '-f', stream['codec_name'], 'pipe:1')
    frames, extensions, buffer, consumed = [], 0, b'', 0
    clocked = FrameClock(packets)
    with tempfile.TemporaryFile() as errors:
        process = start(command, stdout=subprocess.PIPE, stderr=errors)
        while True:
            block = process.stdout.read(1 << 20)
            buffer += block
            position = 0
            while len(buffer) - position >= (HEADER_BYTES if block else 8):
                try:
                    read = read_dolby_frame(buffer[position:position + HEADER_BYTES])
                except ValueError:
                    read = None
                if read is None:
                    following = buffer.find(b'\x0b\x77', position + 1)
                    position = following if following >= 0 else len(buffer)
                    continue
                found, length = read
                if len(buffer) - position < length:
                    break
                if found['independent']:
                    blocks = 6
                    if found['format'] == 'E-AC-3' and buffer[position + 4] >> 6 != 3:
                        blocks = (1, 2, 3, 6)[buffer[position + 4] >> 4 & 3]
                    when = clocked.at(consumed + position, blocks * 256 / found['rate'])
                    frames.append((when, found))
                    if len(frames) % 20000 == 0:
                        report_progress(when)
                else:
                    extensions += 1
                position += length
            consumed += position
            buffer = buffer[position:]
            if not block:
                break
        finish(process, errors)
    return frames, extensions


def scan(path, movie, report_progress, status=None):
    packets = read_packets(path, report_progress)
    total = int(movie['format'].get('size') or os.path.getsize(path))
    lines = ['WHOLE-FILE SCAN (every packet read; nothing decoded)',
             'Bit rates are measured over stretches of 1 second and of 10 seconds.', '']
    numbers = Counter()
    for stream in movie['streams']:
        kind = stream['codec_type']
        if kind not in {'video', 'audio', 'subtitle'} or stream.get('disposition', {}).get('attached_pic'):
            continue
        numbers[kind] += 1
        entries = packets.get(stream['index'])
        RECORD.target, RECORD.group = stream['index'], 'Measured across the whole file'
        lines.append(title(stream, numbers[kind]))
        if not entries:
            lines.extend(('  No packets.', ''))
            continue
        if kind != 'subtitle':
            timed = timed_packets(entries)
            if next(iter(timed), None) is not None:
                lines.extend(bit_rate_lines(timed))
        lines.extend(structure_lines(stream, entries, total))
        if stream.get('codec_name') in {'ac3', 'eac3'}:
            label = f'Reading Dolby settings, audio track {numbers[kind]}…'
            update = status(label) if status else report_progress
            frames, extensions = read_dolby_track(path, stream, entries, update)
            lines.extend(dolby_report(frames, extensions, stream.get('channels')))
            RECORD.group = 'Measured across the whole file'
        lines.append('')
    used = sum(sum(entries.sizes) for entries in packets.values())
    RECORD.target, RECORD.group = 'file', 'Measured across the whole file'
    spans = list(RECORD.spans)
    lines.append(f'Container overhead and other data: {max(total - used, 0):,} bytes '
                 f'({max(total - used, 0) * 100 / max(total, 1):.2f}% of the file)')
    RECORD.add('scan.overhead', 'Container overhead and other data',
               f'{max(total - used, 0):,} bytes ({max(total - used, 0) * 100 / max(total, 1):.2f}% of the file)',
               max(total - used, 0), f'{max(total - used, 0):,} bytes')
    if spans:
        RECORD.add('scan.duration', 'Measured duration', clock(max(spans)), max(spans), f'{max(spans):.3f} s')
    return '\n'.join(lines)


def run_tool(command):
    with tempfile.TemporaryFile() as errors:
        process = start(command, stdout=subprocess.DEVNULL, stderr=errors)
        finish(process, errors)
        errors.seek(0)
        return errors.read().decode(errors='replace')


def loudness(path, movie, failures):
    # FFmpeg counts from the file's start. The other figures use the file's own times.
    begins = float(movie['format'].get('start_time') or 0)
    lines = ['LOUDNESS AND PEAKS (audio decoded without Dolby range compression)', '']
    number = 0
    for stream in movie['streams']:
        if stream['codec_type'] != 'audio':
            continue
        number += 1
        RECORD.target, RECORD.group = stream['index'], 'Loudness and peaks'
        lines.append(title(stream, number))
        decoder = ('-drc_scale', '0') if stream.get('codec_name') in {'ac3', 'eac3'} else ()
        try:
            text = run_tool((find('ffmpeg'), '-v', 'info', '-hide_banner', '-nostats', '-nostdin', *decoder, '-i', path,
                             '-map', f'0:{stream["index"]}', '-af',
                             'ebur128=peak=true:framelog=quiet,silencedetect=n=-60dB:d=2', '-f', 'null', '-'))
        except RuntimeError as error:
            failures.append(error)
            lines.extend((f'  Could not be measured: {error}', ''))
            continue
        summary = text[text.rfind('Summary:'):]

        def value(pattern):
            found = re.search(pattern, summary)
            return found[1] if found else None

        integrated, spread_value, peak = (value(r'\bI:\s+(-?[\d.]+|-?inf) LUFS'), value(r'LRA:\s+(-?[\d.]+) LU'),
                                          value(r'Peak:\s+(-?[\d.]+|-?inf) dBFS'))
        if integrated:
            lines.append(report_line('Integrated loudness', f'{integrated} LUFS', 'loudness.integrated',
                              None if integrated.endswith('inf') else float(integrated)))
            lines.append(report_line('Loudness range', f'{spread_value} LU' if spread_value is not None else 'not measured',
                                     'loudness.range', float(spread_value) if spread_value is not None else None))
        if peak:
            warning = '  (reaches full scale: possible clipping)' if peak not in ('-inf',) and float(peak) >= 0 else ''
            lines.append(report_line('True peak', f'{peak} dBFS', 'loudness.true_peak', None if peak.endswith('inf') else float(peak),
                              note=warning))
        silences = [(float(end) - float(length), float(length)) for end, length in
                    re.findall(r'silence_end: (-?[\d.]+) \| silence_duration: ([\d.]+)', text)]
        if silences:
            longest = max(silences, key=lambda item: item[1])
            lines.append(report_line('Silences of 2 s or more', f'{len(silences)}, longest {longest[1]:.1f} s '
                              f'at {clock(begins + max(longest[0], 0))}', 'loudness.silences', len(silences)))
        else:
            lines.append(report_line('Silences of 2 s or more', 'none', 'loudness.silences', 0))
        lines.append('')
    if not number:
        lines.append('The file has no audio.')
    return '\n'.join(lines)


# SMPTE ST 2084 (PQ): turn a signal level from 0 to 1 into brightness in candelas per square metre.
def pq_brightness(level):
    m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
    power = max(level, 0) ** (1 / m2)
    return 10000 * (max(power - c1, 0) / (c2 - c3 * power)) ** (1 / m1)


def picture(path, movie, report_progress):
    lines = ['PICTURE CHECK (video decoded)', '']
    number = 0
    for stream in movie['streams']:
        if stream['codec_type'] != 'video' or stream.get('disposition', {}).get('attached_pic'):
            continue
        number += 1
        RECORD.target, RECORD.group = stream['index'], 'Picture check'
        lines.append(title(stream, number))
        command = (find('ffprobe'), '-v', 'error', '-threads', '0', '-select_streams', str(stream['index']),
                   '-show_frames', '-show_entries',
                   'frame=pict_type,interlaced_frame,top_field_first,best_effort_timestamp_time',
                   '-of', 'compact=p=0', path)
        types, scans = Counter(), Counter()
        with tempfile.TemporaryFile() as errors:
            process = start(command, stdout=subprocess.PIPE, stderr=errors, text=True)
            for count, line in enumerate(process.stdout, 1):
                fields = dict(piece.split('=', 1) for piece in line.strip().split('|') if '=' in piece)
                if 'pict_type' not in fields:
                    continue
                types[fields['pict_type']] += 1
                scans['progressive' if fields.get('interlaced_frame') == '0' else
                      'interlaced, top field first' if fields.get('top_field_first') == '1' else
                      'interlaced, bottom field first'] += 1
                if count % 2000 == 0 and fields.get('best_effort_timestamp_time', 'N/A') != 'N/A':
                    report_progress(float(fields['best_effort_timestamp_time']))
            status = process.wait()
            children.remove(process)
            errors.seek(0)
            problems = [line for line in errors.read().decode(errors='replace').splitlines() if line.strip()]
        total = sum(types.values())
        lines.append(report_line('Frames decoded', f'{total:,}', 'picture.frames', total))
        for name, count in sorted(types.items()):
            lines.append(report_line(f'{name} frames', f'{count:,} ({count * 100 / max(total, 1):.1f}%)', f'picture.frames_{name}', count))
        for name, count in scans.most_common():
            lines.append(report_line(f'Pictures marked {name}', f'{count * 100 / max(total, 1):.1f}%', 'picture.scan_' + name.split(',')[0],
                              count * 100 / max(total, 1)))
        if status:
            lines.append(report_line('Decoding stopped early', 'the file may be damaged', 'picture.stopped_early', 1))
        lines.append(report_line('Decoding messages', f'{len(problems) or "none"}', 'picture.messages', len(problems)))
        lines.extend(f'    {line[:160]}' for line in problems[:5])
        if stream.get('color_transfer') == 'smpte2084':
            text = run_tool((find('ffmpeg'), '-v', 'info', '-hide_banner', '-nostats', '-nostdin', '-i', path,
                             '-map', f'0:{stream["index"]}', '-vf',
                             'format=yuv420p10le,signalstats,metadata=print:key=lavfi.signalstats.YMAX',
                             '-f', 'null', '-'))
            peaks = [float(value) for value in re.findall(r'signalstats\.YMAX=([\d.]+)', text)]
            if peaks:
                limited = stream.get('color_range') != 'pc'
                level = (max(peaks) - 64) / 876 if limited else max(peaks) / 1023
                lines.append(report_line('Brightest point (estimate)', f'{pq_brightness(min(level, 1)):,.0f} cd/m², from '
                                  'brightness only. This is not the official MaxCLL figure.', 'picture.brightest',
                                  pq_brightness(min(level, 1))))
        lines.append('')
    if not number:
        lines.append('The file has no video.')
    return '\n'.join(lines)


def analyse(path, stages, emit=print):
    movie = probe(path)
    duration = float(movie['format'].get('duration') or 0)
    begins, failures = float(movie['format'].get('start_time') or 0), []

    def progress(label):
        def update(seconds):
            if duration:
                emit(f'MEEDYA_ANALYSIS_STATUS={label} {min(max((seconds - begins) / duration, 0), 1):.0%}')
        return update

    def status(label):
        emit(f'MEEDYA_ANALYSIS_STATUS={label}')
        return progress(label)

    work = {'scan': ('Scanning the whole file…',
                     lambda: scan(path, movie, progress('Scanning the whole file…'), status)),
            'loudness': ('Measuring loudness…', lambda: loudness(path, movie, failures)),
            'picture': ('Checking the picture…', lambda: picture(path, movie, progress('Checking the picture…')))}
    for stage in work:
        if stage not in stages:
            continue
        label, job = work[stage]
        emit(f'MEEDYA_ANALYSIS_STATUS={label}')
        try:
            text = job()
        except (OSError, RuntimeError, ValueError, LookupError, ArithmeticError, MemoryError) as error:
            failures.append(error)
            text = f'{label.rstrip("…")} failed: {error}'
        emit('MEEDYA_ANALYSIS=' + json.dumps(text))
        # The same figures as the text, as facts the Properties view puts in each track (#349, package P3).
        document = RECORD.document(stage)
        if document['sections']:
            emit('MEEDYA_ANALYSIS_FACTS=' + json.dumps(document, allow_nan=False))
        RECORD.reset()
    return not failures


def main(arguments):
    signal.signal(signal.SIGTERM, stop)
    path, stages = arguments[0], set(arguments[1].split(','))
    sys.stdout.reconfigure(line_buffering=True)
    threading.Thread(target=stop_when_orphaned, args=(os.getppid(),), daemon=True).start()
    if not analyse(os.path.abspath(path), stages):
        raise SystemExit(INCOMPLETE)


if __name__ == '__main__':
    main(sys.argv[1:])
