# The exact picture times of the chapter editor's player and the Join player, against the worker's own arithmetic (#390 WP4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A Swift check program (tests/picture_times_check.swift, no window) reads FFprobe packet tables and real clips with the
app's own code (src/TrimPlayer.swift, ClipTimeline) and its answers are compared with `chapters.seconds_to_ns` and
`chapter_files.frame_times`, which the worker's `not-on-a-frame` check uses. Nothing is launched or played.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and ffprobe."""
from fractions import Fraction
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapters

SWIFTC = shutil.which('swiftc')
FFMPEG = shutil.which('ffmpeg')
FFPROBE = shutil.which('ffprobe')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
FILES = ('TrimPlayer.swift', 'ChapterPlayer.swift', 'ChapterModel.swift', 'LossNotice.swift', 'ResizableSheet.swift',
         'SettingsStore.swift')
PLAYER = (ROOT / 'src' / 'ChapterPlayer.swift').read_text(encoding='utf-8')
EDITOR = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')


def packet_table(rows, base, hide_pts=False):
    """FFprobe's compact packet table as the app asks for it: one line per packet, then the stream's time base (no section names, as `compact=p=0` prints)."""
    lines = []
    for pts, duration, flags in rows:
        decimal = f'{float(Fraction(pts) * Fraction(base)):.6f}'
        parts = [] if hide_pts else [f'pts={pts}']
        parts += [f'pts_time={decimal}', f'dts={pts}', f'dts_time={decimal}']
        parts += [f'duration={duration}', f'duration_time={float(Fraction(duration) * Fraction(base)):.6f}', f'flags={flags}']
        lines.append('|'.join(parts))
    lines.append(f'time_base={base}')
    return '\n'.join(lines) + '\n'


@unittest.skipUnless(SWIFTC and FFMPEG and FFPROBE, 'swiftc, FFmpeg and ffprobe are needed')
class ExactPictureTimes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name).resolve()
        cls.program = cls.root / 'picture-times-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(cls.root / 'cache'),
             *[str(ROOT / 'src' / name) for name in FILES], str(ROOT / 'tests' / 'picture_times_check.swift'),
             '-o', str(cls.program)], capture_output=True, text=True, timeout=900)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])

    def run_check(self, *arguments):
        done = subprocess.run([str(self.program), *map(str, arguments)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.strip().splitlines()
        self.assertEqual(lines[-1], 'PASSED', done.stdout)
        return json.loads(lines[-2]) if len(lines) > 1 else None

    def test_the_fixed_checks(self):
        self.run_check('labels')

    def test_every_picture_time_equals_the_workers_for_common_and_odd_time_bases(self):
        generator = random.Random(390)
        for base in ('1/24000', '1/1000', '1/90000', '1/48000', '1/30000', '1/1024', '1/2048', '1/600'):
            ticks = sorted(generator.sample(range(0, 5_000_000), 200))
            # Odd tick counts on 1/1024 and 1/2048 land exactly halfway between two nanoseconds: ties must agree.
            ticks += [1, 3, 5, 1001, 99_999_999]
            rows = [(pts, generator.choice((0, 1001, 1000, 3003)) or 1, 'K_') for pts in ticks]
            file = self.root / 'table.txt'
            file.write_text(packet_table(rows, base), encoding='utf-8')
            found = self.run_check('table', file)
            expected = [[chapters.seconds_to_ns(Fraction(pts) * Fraction(base)),
                         chapters.seconds_to_ns(Fraction(duration) * Fraction(base))] for pts, duration, _ in rows]
            self.assertEqual(found, expected, base)

    def test_a_negative_start_and_a_packet_without_a_whole_number_time(self):
        file = self.root / 'negative.txt'
        file.write_text('pts=-2002|pts_time=-0.083417|dts=-2002|dts_time=-0.083417|duration=1001|duration_time=0.041708|flags=K_\n'
                        'pts=N/A|pts_time=0.041708|dts=N/A|dts_time=N/A|duration=N/A|duration_time=N/A|flags=__\n'
                        'time_base=1/24000\n', encoding='utf-8')
        found = self.run_check('table', file)
        self.assertEqual(found[0], [chapters.seconds_to_ns(Fraction(-2002, 24000)), chapters.seconds_to_ns(Fraction(1001, 24000))])
        # No whole numbers: the decimal text stays, and nothing exact is claimed.
        self.assertIsNone(found[1])

    def test_a_table_without_whole_numbers_gives_none_and_a_lookup_then_says_so(self):
        file = self.root / 'plain.txt'
        file.write_text('pts_time=0.000000|dts_time=0.000000|duration_time=0.040000|flags=K_\n'
                        'pts_time=0.040000|dts_time=0.040000|duration_time=0.040000|flags=__\n', encoding='utf-8')
        # No time base and no whole numbers: no exact times at all.
        self.assertEqual(self.run_check('table', file), [])
        self.assertEqual(self.run_check('lookup', file, 1000), [None])

    def test_on_a_picture_means_exactly_on_it_and_one_microsecond_off_is_not(self):
        base = '1/24000'
        ticks = [0, 1001, 2002, 3003, 4004]
        file = self.root / 'lookup.txt'
        file.write_text(packet_table([(pts, 1001, 'K_') for pts in ticks], base), encoding='utf-8')
        times = [chapters.seconds_to_ns(Fraction(pts, 24000)) for pts in ticks]
        asked = [times[2], times[2] + 1000, times[2] - 1000, times[2] + 1, times[0] - 5, times[4] + 10 ** 9]
        found = self.run_check('lookup', file, *asked)
        # On the picture; one microsecond after it is still shown at that picture but not on it; one microsecond before
        # it falls back to the picture before; a time before the first picture gives picture 0, not on it.
        self.assertEqual(found, [[2, 1], [2, 0], [1, 0], [2, 0], [0, 0], [4, 0]])

    def test_the_end_of_the_last_picture_is_exact(self):
        base = '1/24000'
        rows = [(0, 1001, 'K_'), (1001, 1001, '__'), (2002, 1001, '__')]
        file = self.root / 'last.txt'
        file.write_text(packet_table(rows, base), encoding='utf-8')
        start, duration = self.run_check('table', file)[-1]
        self.assertEqual(start + duration, chapters.seconds_to_ns(Fraction(3003, 24000)))

    def test_a_real_clip_reads_the_same_times_as_the_workers_not_on_a_frame_check(self):
        for name, extra in (('ntsc.mp4', ['-r', '24000/1001']), ('ntsc.mkv', ['-r', '24000/1001']), ('fast.mkv', ['-r', '25'])):
            clip = self.root / name
            subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:d=3', *extra, '-c:v', 'mpeg4', '-bf', '2',
                            str(clip)], check=True, timeout=120)
            found = self.run_check('read', clip)
            worker = [chapters.seconds_to_ns(time) for time in chapter_files.frame_times(str(clip), {'ffprobe': FFPROBE})]
            self.assertEqual(found, worker, name)
            self.assertGreater(len(found), 60)


class TheEditorUsesThem(unittest.TestCase):
    """What the Swift sources must say, since the windows themselves are not opened here."""

    def test_the_players_use_the_exact_times_and_send_the_last_end_exactly(self):
        self.assertIn('timeline.pictures[frame].exactNs ??', PLAYER)
        self.assertRegex(PLAYER, r'frame\(atOrBeforeExact: time\) \{ return \(number, timeline\.pictures\[number\]\.exactNs == time\) \}')
        # The last picture's end is whole nanoseconds, not rounded milliseconds.
        self.assertIn('return .nanoseconds(start + length)', PLAYER)
        self.assertNotRegex(PLAYER, r'\.milliseconds\(\(\(picture\.time')
        # The picture-number field takes the same exact end.
        self.assertIn('return .some(player.endTime())', EDITOR)
        self.assertNotIn('pictures[count - 1].time + video.timeline!.pictures[count - 1].duration', EDITOR)

    def test_the_join_player_writes_nine_places_and_asks_ffprobe_for_the_whole_numbers(self):
        trim = (ROOT / 'src' / 'TrimPlayer.swift').read_text(encoding='utf-8')
        self.assertIn('timeline.exactLabel(of: model.frame)', trim)
        self.assertIn('timeline.exactEndLabel(of: model.frame)', trim)
        self.assertIn('packet=pts,pts_time,dts,dts_time,duration,duration_time,flags:stream=time_base', trim)
        app = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('to the nanosecond (up to nine decimal places)', app)
        self.assertNotIn('to the millisecond', app)


if __name__ == '__main__':
    unittest.main()
