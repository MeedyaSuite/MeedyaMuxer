# The exact picture times of the chapter editor's player and the Join player, against the worker's own arithmetic (#390 WP4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A Swift check program (tests/picture_times_check.swift, no window) reads FFprobe packet tables and real clips with the
app's own code (src/apple/TrimPlayer.swift, ClipTimeline) and its answers are compared with `chapters.seconds_to_ns` and
`chapter_files.frame_times`, which the worker's `not-on-a-frame` check uses. Nothing is launched or played.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and ffprobe."""
# Fraction does exact rational arithmetic (a tick count times a time base) with no floating-point rounding.
from fractions import Fraction
# json decodes the single JSON line the Swift check prints before PASSED.
import json
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# Path builds file paths.
from pathlib import Path
# random.Random(seed) makes a repeatable set of test timestamps.
import random
# shutil.which finds the tools on PATH.
import shutil
# subprocess runs swiftc, FFmpeg and the check program.
import subprocess
# sys.path is extended below to import from src/ and tests/.
import sys
# tempfile makes the scratch build folder.
import tempfile
# unittest is the test framework.
import unittest

# The repository root (this file is in tests/, so parents[1] is one level up).
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable for the worker modules compared against.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make tests/ importable too.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# chapter_files.frame_times is the worker's own list of picture times.
import chapter_files
# chapters.seconds_to_ns is the worker's rounding rule from seconds to whole nanoseconds.
import chapters

# Swift compiler path, or None (the real-build tests are then skipped).
SWIFTC = shutil.which('swiftc')
# FFmpeg path, or None; used to make test clips.
FFMPEG = shutil.which('ffmpeg')
# FFprobe path, or None; used by the worker code under comparison.
FFPROBE = shutil.which('ffprobe')
# Processor type, so swiftc builds for this Mac.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# The app's Swift files that the picture-times check is compiled with.
FILES = ('TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ChapterPlayer.swift', 'ChapterModel.swift', 'LossNotice.swift', 'ResizableSheet.swift',
         'SettingsStore.swift')
# Source text of the chapter player, pinned by TheEditorUsesThem below.
PLAYER = (ROOT / 'src' / 'apple' / 'ChapterPlayer.swift').read_text(encoding='utf-8')
# Source text of the chapter editor, pinned by TheEditorUsesThem below.
EDITOR = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')


# Builds text in the layout of FFprobe's "compact" packet output, so the Swift reader can be fed a table without
# running FFprobe. rows are (pts, duration, flags) in time-base ticks; base is the time base such as '1/24000';
# hide_pts leaves out the whole-number pts field, as some files do. Returns the table text ending in a newline.
def packet_table(rows, base, hide_pts=False):
    """FFprobe's compact packet table as the app asks for it: one line per packet, then the stream's time base (no section names, as `compact=p=0` prints)."""
    # Lines of the table, joined at the end.
    lines = []
    # One FFprobe line per packet.
    for pts, duration, flags in rows:
        # The decimal seconds text FFprobe prints beside the tick count: ticks times time base, six decimal places.
        decimal = f'{float(Fraction(pts) * Fraction(base)):.6f}'
        # The whole-number pts field is left out when hide_pts is set.
        parts = [] if hide_pts else [f'pts={pts}']
        # Presentation and decode times, both as the same decimal text and ticks (these tests do not reorder pictures).
        parts += [f'pts_time={decimal}', f'dts={pts}', f'dts_time={decimal}']
        # The duration in ticks and in seconds, then the keyframe flags (K_ is a keyframe).
        parts += [f'duration={duration}', f'duration_time={float(Fraction(duration) * Fraction(base)):.6f}', f'flags={flags}']
        # Fields are separated by a vertical bar in compact format.
        lines.append('|'.join(parts))
    # The final line states the stream's time base, which the app needs to turn ticks into time.
    lines.append(f'time_base={base}')
    # Newline-terminated text.
    return '\n'.join(lines) + '\n'


# Protects #390 WP4: the player must show and look up picture times to the exact nanosecond, identical to the worker's
# arithmetic, or "not on a frame" answers would differ between the app and the worker. It builds the real Swift code.
@unittest.skipUnless(SWIFTC and FFMPEG and FFPROBE, 'swiftc, FFmpeg and ffprobe are needed')
class ExactPictureTimes(unittest.TestCase):
    # Compiles the Swift check once for the whole class.
    @classmethod
    def setUpClass(cls):
        # A scratch folder removed when the class is finished.
        holder = tempfile.TemporaryDirectory()
        # Cleanup runs after the last test even if the build fails.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path (no symlinks) of the scratch folder.
        cls.root = Path(holder.name).resolve()
        # Where the compiled check goes.
        cls.program = cls.root / 'picture-times-check'
        # Compile the app files and the check; -parse-as-library because the check has an explicit entry point.
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             # Build for macOS 13 on this machine's architecture, with a private module cache.
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(cls.root / 'cache'),
             *[str(ROOT / 'src' / src_folder(name) / name) for name in FILES], str(ROOT / 'tests' / 'picture_times_check.swift'),
             '-o', str(cls.program)], capture_output=True, text=True, timeout=900)
        # Non-zero exit means a compile error.
        if built.returncode:
            # Show the end of the compiler output.
            raise RuntimeError(built.stderr[-3000:])

    # Runs the check with the given arguments (a mode name then its inputs); asserts it ends with PASSED; returns the
    # JSON on the line before PASSED, or None if there was none.
    def run_check(self, *arguments):
        # Arguments are converted to text because paths and numbers are mixed.
        done = subprocess.run([str(self.program), *map(str, arguments)], capture_output=True, text=True, timeout=120)
        # Exit code 0 is required; the message holds both streams for diagnosis.
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # Output lines without surrounding blank space.
        lines = done.stdout.strip().splitlines()
        # The last line is always PASSED on success.
        self.assertEqual(lines[-1], 'PASSED', done.stdout)
        # The result data, if any, is the JSON on the second-to-last line.
        return json.loads(lines[-2]) if len(lines) > 1 else None

    # Scenario: the check's built-in fixed cases (picture-time labels). A failure means the app's displayed labels are wrong.
    def test_the_fixed_checks(self):
        # 'labels' mode runs those cases inside the Swift program.
        self.run_check('labels')

    # Scenario: 200 random plus a few awkward tick counts on eight time bases are read by the Swift code and compared
    # with the worker's exact conversion. A failure means the app and worker would disagree on some picture's time.
    def test_every_picture_time_equals_the_workers_for_common_and_odd_time_bases(self):
        # A seeded generator so the run is repeatable (390 is the issue number).
        generator = random.Random(390)
        # Time bases seen in real files: 24000-based film, milliseconds, 90 kHz broadcast, audio rates, and powers of two.
        for base in ('1/24000', '1/1000', '1/90000', '1/48000', '1/30000', '1/1024', '1/2048', '1/600'):
            # 200 distinct random tick counts, in increasing order as packets are listed.
            ticks = sorted(generator.sample(range(0, 5_000_000), 200))
            # Odd tick counts on 1/1024 and 1/2048 land exactly halfway between two nanoseconds: ties must agree.
            ticks += [1, 3, 5, 1001, 99_999_999]
            # Each packet gets a random typical duration (0 is turned into 1 by "or 1" because zero means unknown).
            rows = [(pts, generator.choice((0, 1001, 1000, 3003)) or 1, 'K_') for pts in ticks]
            # Where the table is written for the Swift check to read.
            file = self.root / 'table.txt'
            # Write the table text.
            file.write_text(packet_table(rows, base), encoding='utf-8')
            # Ask the Swift code for its [start, duration] pairs in nanoseconds.
            found = self.run_check('table', file)
            # The worker's answer for the same packets, using exact fractions.
            expected = [[chapters.seconds_to_ns(Fraction(pts) * Fraction(base)),
                         chapters.seconds_to_ns(Fraction(duration) * Fraction(base))] for pts, duration, _ in rows]
            # They must match exactly; the time base is the failure message.
            self.assertEqual(found, expected, base)

    # Scenario: a table whose first packet starts before zero and whose second has no whole-number times (N/A). A
    # failure means negative starts are mangled or unknown values are invented.
    def test_a_negative_start_and_a_packet_without_a_whole_number_time(self):
        # The table file for this case.
        file = self.root / 'negative.txt'
        # Line 1: a normal packet at -2002 ticks. Line 2: pts and duration are N/A. Last line: the time base.
        file.write_text('pts=-2002|pts_time=-0.083417|dts=-2002|dts_time=-0.083417|duration=1001|duration_time=0.041708|flags=K_\n'
                        'pts=N/A|pts_time=0.041708|dts=N/A|dts_time=N/A|duration=N/A|duration_time=N/A|flags=__\n'
                        'time_base=1/24000\n', encoding='utf-8')
        # The Swift reader's result for both packets.
        found = self.run_check('table', file)
        # The first packet is exact, including its negative start.
        self.assertEqual(found[0], [chapters.seconds_to_ns(Fraction(-2002, 24000)), chapters.seconds_to_ns(Fraction(1001, 24000))])
        # No whole numbers: the decimal text stays, and nothing exact is claimed.
        self.assertIsNone(found[1])

    # Scenario: a table with decimal times only and no time base. A failure means the app would claim exact times it
    # cannot know, or a lookup would answer something other than "unknown".
    def test_a_table_without_whole_numbers_gives_none_and_a_lookup_then_says_so(self):
        # The table file for this case.
        file = self.root / 'plain.txt'
        # Two packets with decimal times only and no time_base line.
        file.write_text('pts_time=0.000000|dts_time=0.000000|duration_time=0.040000|flags=K_\n'
                        'pts_time=0.040000|dts_time=0.040000|duration_time=0.040000|flags=__\n', encoding='utf-8')
        # No time base and no whole numbers: no exact times at all.
        self.assertEqual(self.run_check('table', file), [])
        # A lookup of one nanosecond-scale time (1000) has no exact picture to answer with, so it returns null.
        self.assertEqual(self.run_check('lookup', file, 1000), [None])

    # Scenario: look up times exactly on, a microsecond either side of, before and after a picture. A failure means
    # "on a frame" would be fuzzy (accepting near misses) or the wrong picture would be chosen.
    def test_on_a_picture_means_exactly_on_it_and_one_microsecond_off_is_not(self):
        # Film time base, so each picture is 1001 ticks apart (about 41.7 ms).
        base = '1/24000'
        # Start times in ticks of five pictures.
        ticks = [0, 1001, 2002, 3003, 4004]
        # Table file for the lookup.
        file = self.root / 'lookup.txt'
        # Every picture lasts 1001 ticks and the first is a keyframe.
        file.write_text(packet_table([(pts, 1001, 'K_') for pts in ticks], base), encoding='utf-8')
        # The same start times in nanoseconds.
        times = [chapters.seconds_to_ns(Fraction(pts, 24000)) for pts in ticks]
        # Query times: exactly on picture 2; +1 microsecond; -1 microsecond; +1 nanosecond; 5 ns before the first picture; 1 second past the last.
        asked = [times[2], times[2] + 1000, times[2] - 1000, times[2] + 1, times[0] - 5, times[4] + 10 ** 9]
        # The Swift lookup's answers as [picture number, 1 if exactly on it else 0].
        found = self.run_check('lookup', file, *asked)
        # On the picture; one microsecond after it is still shown at that picture but not on it; one microsecond before
        # it falls back to the picture before; a time before the first picture gives picture 0, not on it.
        self.assertEqual(found, [[2, 1], [2, 0], [1, 0], [2, 0], [0, 0], [4, 0]])

    # Scenario: start plus duration of the final packet. A failure means the end of the clip (used for the last
    # chapter or trim end) would be rounded rather than exact.
    def test_the_end_of_the_last_picture_is_exact(self):
        # Film time base.
        base = '1/24000'
        # Three pictures of 1001 ticks each; the first is a keyframe.
        rows = [(0, 1001, 'K_'), (1001, 1001, '__'), (2002, 1001, '__')]
        # Table file for this case.
        file = self.root / 'last.txt'
        # Write it.
        file.write_text(packet_table(rows, base), encoding='utf-8')
        # Unpack the last [start, duration] pair (negative index -1 is the final entry).
        start, duration = self.run_check('table', file)[-1]
        # The end is exactly 3003 ticks of 1/24000 second.
        self.assertEqual(start + duration, chapters.seconds_to_ns(Fraction(3003, 24000)))

    # Scenario: real FFmpeg clips (NTSC MP4, NTSC MKV, 25 fps MKV, with B-frames) are read by the Swift code and by the
    # worker. A failure means real files give different picture times in the app and the worker.
    def test_a_real_clip_reads_the_same_times_as_the_workers_not_on_a_frame_check(self):
        # Clip name and the frame-rate option: 23.976 fps as 24000/1001, and plain 25 fps.
        for name, extra in (('ntsc.mp4', ['-r', '24000/1001']), ('ntsc.mkv', ['-r', '24000/1001']), ('fast.mkv', ['-r', '25'])):
            # Output path for this clip.
            clip = self.root / name
            # Make a 3-second 160x90 test pattern with MPEG-4 video and two B-frames (-bf 2) so display order differs from decode order.
            subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:d=3', *extra, '-c:v', 'mpeg4', '-bf', '2',
                            str(clip)], check=True, timeout=120)
            # The Swift code's list of picture times for this clip.
            found = self.run_check('read', clip)
            # The worker's own list, converted to nanoseconds the same way.
            worker = [chapters.seconds_to_ns(time) for time in chapter_files.frame_times(str(clip), {'ffprobe': FFPROBE})]
            # The lists must be identical.
            self.assertEqual(found, worker, name)
            # Sanity: 3 seconds at 24 or 25 fps is over 60 pictures, so an empty or truncated list would be caught.
            self.assertGreater(len(found), 60)


# Protects the wiring: the Swift sources must call the exact-time code. The windows are not opened in tests, so these
# tests read the Swift source as text and pin the key lines.
class TheEditorUsesThem(unittest.TestCase):
    """What the Swift sources must say, since the windows themselves are not opened here."""

    # Scenario: pin the exact-time calls in the chapter player and editor. A failure means a source edit has gone back
    # to rounded milliseconds or to inexact end times.
    def test_the_players_use_the_exact_times_and_send_the_last_end_exactly(self):
        # The player prefers each picture's exact nanosecond time.
        self.assertIn('timeline.pictures[frame].exactNs ??', PLAYER)
        # The on-a-picture test compares the exact time, not a rounded one.
        self.assertRegex(PLAYER, r'frame\(atOrBeforeExact: time\) \{ return \(number, timeline\.pictures\[number\]\.exactNs == time\) \}')
        # The last picture's end is whole nanoseconds, not rounded milliseconds.
        self.assertIn('return .nanoseconds(start + length)', PLAYER)
        # The old millisecond rounding expression must be gone.
        self.assertNotRegex(PLAYER, r'\.milliseconds\(\(\(picture\.time')
        # The picture-number field takes the same exact end.
        self.assertIn('return .some(player.endTime())', EDITOR)
        # The old inexact last-picture end calculation must be gone from the editor.
        self.assertNotIn('pictures[count - 1].time + video.timeline!.pictures[count - 1].duration', EDITOR)

    # Scenario: pin the Join player's nine-decimal labels, its FFprobe request, and the app's help text. A failure
    # means the Join player would show millisecond times or lack the whole-number packet fields.
    def test_the_join_player_writes_nine_places_and_asks_ffprobe_for_the_whole_numbers(self):
        # The Join player's source text.
        trim = (ROOT / 'src' / 'apple' / 'TrimPlayer.swift').read_text(encoding='utf-8')
        # It labels the picture start and end with the exact-label functions.
        self.assertIn('timeline.exactLabel(of: model.frame)', trim)
        # The end label uses the matching function.
        self.assertIn('timeline.exactEndLabel(of: model.frame)', trim)
        # The FFprobe request asks for tick counts and the stream time base, not only decimal seconds.
        self.assertIn('packet=pts,pts_time,dts,dts_time,duration,duration_time,flags:stream=time_base', trim)
        # The app's main source holds the user-facing wording.
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The help text says nanosecond precision.
        self.assertIn('to the nanosecond (up to nine decimal places)', app)
        # The old millisecond wording must be gone.
        self.assertNotIn('to the millisecond', app)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
