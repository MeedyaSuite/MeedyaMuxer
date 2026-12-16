# The optional quick check of a joined MKV: around the join points and the end only, and nothing missing from its index.
# Copyright © 2026 MWBM Partners. All rights reserved.

# File purpose: D-330 lets a person turn on a quick check of a join, off by default. Instead of reading every packet of
# the sections and the joined file, it reads the packets near the start and end of each section, finds the same packets in
# the joined file around each join point and at its end, and checks that every keyframe the sections' indexes list is
# listed at its place in the joined file's index. A packet lost or changed between those places is NOT found, which is
# why the Run Log must say that such a file was only partly checked.
# How it fits: src/engine/remux_helper.py gives a Windows object to verify_join_packets, which applies the same rules to the
# packets it hands over as to a whole file's. Anything this cannot do, or anything it finds wrong, makes the caller run
# the full check instead: the quick check can only accept a file, never refuse one.
# Tools: FFprobe reads the windows (its -read_intervals option), mkvextract reads the index ("cues").
# https://ffmpeg.org/ffprobe.html and https://mkvtoolnix.download/doc/mkvextract.html
"""Read only the ends of each section and the join points. host is the worker module (src/engine/remux_helper.py)."""
# bisect finds the nearest index entry in a sorted list. https://docs.python.org/3/library/bisect.html
from bisect import bisect_left
# Fraction gives exact times. https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# json reads mkvmerge's description of a file. https://docs.python.org/3/library/json.html
import json
# Path is the object-style file path. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

# Seconds of each section's start and end that are compared packet by packet.
WINDOW = 10
# Seconds read beyond a window of a section, so that interleaved packets near its edge are all there.
MARGIN = 3
# Seconds read either side of where a join point is expected in the joined file.
LEEWAY = 5
# A time past the end of any file.
END = Fraction(10 ** 9)


class CannotQuickCheck(ValueError):
    """The quick check cannot be made, or did not pass. The caller then checks the whole file."""


def _time(fields):
    return Fraction(fields['pts_time'])


class Windows:
    """The windows of one check: the sections (parts), the joined file (output) and their probes (movies)."""

    def __init__(self, host, parts, output, movies, scratch):
        self.host, self.parts, self.output, self.movies = host, list(parts), Path(output), movies
        self.scratch = Path(scratch)
        if any(part.suffix.lower() != '.mkv' for part in map(Path, self.parts)) or self.output.suffix.lower() != '.mkv':
            raise CannotQuickCheck('it needs MKV sections')
        if not host.mkv_tool_path('mkvextract') or not host.mkv_tool_path('mkvmerge'):
            raise CannotQuickCheck('MKVToolNix is not installed')
        self.starts, self.lengths = [], []
        for movie in movies:
            length = Fraction(movie['format'].get('duration') or 0)
            if length <= 0:
                raise CannotQuickCheck('a section\'s length is not stated')
            self.starts.append(Fraction(movie['format'].get('start_time') or 0))
            self.lengths.append(length)
        # Where each section is expected to begin in the joined file, and where the last ends.
        self.places = [sum(self.lengths[:number], Fraction(0)) for number in range(len(self.parts) + 1)]
        # For each section, a list of blocks (start window, end window, or the whole), each {stream: [fields]}.
        self.blocks = []

    def _read(self, path, window=None):
        rows = []
        self.host.scan_join_packets(path, lambda index, fields: rows.append((index, fields)), window=window)
        streams = {}
        for index, fields in rows:
            streams.setdefault(index, []).append(fields)
        return streams

    def source(self, segment, consume):
        """Read the start and end of one section and hand their packets over in file order."""
        part, start, length = self.parts[segment], self.starts[segment], self.lengths[segment]
        if length <= 2 * (WINDOW + MARGIN):
            blocks = [self._read(part)]
        else:
            # No start given: a seek, even to the first time, can pass over sound stored before time zero.
            head = self._read(part, (None, start + WINDOW + MARGIN))
            for index, rows in head.items():
                # Up to and including the first packet past the window, in file order.
                past = next((number for number, fields in enumerate(rows) if _time(fields) >= start + WINDOW), None)
                if past is not None:
                    head[index] = rows[:past + 1]
            tail = self._read(part, (start + length - WINDOW - MARGIN, END))
            for index, rows in tail.items():
                first = next((number for number, fields in enumerate(rows)
                              if _time(fields) >= start + length - WINDOW), len(rows))
                tail[index] = rows[first:]
            blocks = [head, tail]
        self.blocks.append(blocks)
        for block in blocks:
            for index, rows in block.items():
                for fields in rows:
                    consume(index, fields)

    def _intervals(self):
        wanted = []
        last = len(self.parts) - 1
        for number in range(len(self.parts)):
            begin, end = self.places[number], self.places[number + 1]
            finish = END if number == last else end + LEEWAY
            if len(self.blocks[number]) == 1:
                wanted.append((begin - LEEWAY, finish))
            else:
                wanted.append((begin - LEEWAY, begin + WINDOW + MARGIN + LEEWAY))
                wanted.append((end - WINDOW - MARGIN - LEEWAY, finish))
        merged = []
        for low, high in sorted(wanted):
            low = max(low, Fraction(0))
            if merged and low <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], high))
            else:
                merged.append((low, high))
        return merged

    def joined(self, consume):
        """Find the sections' packets in the joined file and hand those stretches of it over."""
        found = {}
        for number, (low, high) in enumerate(self._intervals()):
            # The first window reads from the very start of the file, without seeking.
            for index, rows in self._read(self.output, (low if number else None, high)).items():
                # The reader starts at a keyframe before the window: what is before it belongs to no interval.
                found.setdefault(index, []).extend(
                    fields for fields in rows if (not number or _time(fields) >= low) and _time(fields) < high)
        slots = [track['index'] for track in self.host.probe(self.output)['streams']]
        # Slot by slot, video first: each run is a stretch of the joined file that must hold exactly these packets.
        for slot, index in enumerate(slots):
            runs = self._runs(slot)
            rows = found.get(index, [])
            hashes = {}
            for number, fields in enumerate(rows):
                hashes.setdefault(fields['data_hash'], []).append(number)
            used = 0
            for number, (first, last) in enumerate(runs):
                low = 0 if number == 0 and first[2] else self._find(hashes, rows, first, used)
                high = (len(rows) - 1 if number == len(runs) - 1 and last[2] else self._find(hashes, rows, last, low))
                for fields in rows[low:high + 1]:
                    consume(index, fields)
                used = high + 1

    def _runs(self, slot):
        """The unbroken stretches expected of one track, each as (first, last), where each end is (hash, expected time,
        whether it is the very start or the very end of the join). Sections touch at join points, so the end of one and
        the start of the next are one stretch, and anything put between them shows."""
        pieces = []
        last = len(self.parts) - 1
        for segment, blocks in enumerate(self.blocks):
            streams = [track['index'] for track in self.movies[segment]['streams']]
            for number, block in enumerate(blocks):
                rows = block.get(streams[slot], [])
                if not rows:
                    continue
                shift = self.places[segment] - self.starts[segment]
                ends = [(fields['data_hash'], _time(fields) + shift) for fields in (rows[0], rows[-1])]
                # A start window carries on from the section before; an end window does not carry on from its start.
                carries = number == 0 and bool(pieces) and pieces[-1][2] == segment - 1
                if carries:
                    pieces[-1] = (pieces[-1][0], (*ends[1], segment == last and number == len(blocks) - 1), segment)
                else:
                    pieces.append(((*ends[0], segment == 0 and number == 0),
                                   (*ends[1], segment == last and number == len(blocks) - 1), segment))
        return [(first, end) for first, end, _ in pieces]

    def _find(self, hashes, rows, wanted, after):
        candidates = [number for number in hashes.get(wanted[0], ()) if number >= after]
        if not candidates:
            raise CannotQuickCheck('a packet at a join point was not where it was expected')
        return min(candidates, key=lambda number: abs(_time(rows[number]) - wanted[1]))

    def _cues(self, path, name):
        described = json.loads(self.host.run(self.host.mkv_tool_path('mkvmerge'), '-J', str(path)))
        video = next((track['id'] for track in described.get('tracks', []) if track.get('type') == 'video'), None)
        if video is None:
            raise CannotQuickCheck('a file has no video track to list')
        listing = self.scratch / name
        listing.unlink(missing_ok=True)
        self.host.run(self.host.mkv_tool_path('mkvextract'), str(path), 'cues', f'{video}:{listing}')
        times = []
        for line in listing.read_text(encoding='utf-8').splitlines() if listing.is_file() else ():
            if line.startswith('timestamp='):
                hours, minutes, seconds = line.split()[0].partition('=')[2].split(':')
                times.append(int(hours) * 3600 + int(minutes) * 60 + Fraction(seconds))
        listing.unlink(missing_ok=True)
        if not times:
            raise CannotQuickCheck('a file has no index')
        return sorted(times)

    def index(self, offsets):
        """Every keyframe each section's index lists is in the joined file's index, moved as the section was."""
        written = self._cues(self.output, 'cues-joined.txt')
        for segment, part in enumerate(self.parts):
            for time in self._cues(part, f'cues-{segment}.txt'):
                wanted = time + offsets[segment]
                near = bisect_left(written, wanted)
                if not any(abs(other - wanted) <= Fraction(2, 1000) for other in written[max(near - 1, 0):near + 1]):
                    raise CannotQuickCheck('a keyframe is missing from the joined file\'s index')
