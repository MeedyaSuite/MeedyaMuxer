# Check that the trim player ends every FFmpeg process it starts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Builds src/apple/TrimPlayer.swift with a check program and runs it on generated clips. No window is opened.

Skipped without swiftc, FFmpeg and ffprobe. The sound in the clips is silence.
"""
# Exact ratios for frame times, so values like 17/25 s never suffer rounding error.
from fractions import Fraction
# json writes the case list the Swift check program reads.
import json
# os.mkfifo makes a never-ending named pipe and os.kill ends stray processes.
import os
# Path builds file names.
from pathlib import Path
# shutil.which finds tools on PATH and copyfile duplicates a clip.
import shutil
# signal.SIGKILL is the force-quit used on leftover processes.
import signal
# Compiles and runs the Swift check program and other tools.
import subprocess
# Used only to extend sys.path.
import sys
# Makes throwaway folders.
import tempfile
# time.sleep gives killed processes a second to disappear.
import time
# The test framework.
import unittest

# The repository root; used to find the Swift sources.
ROOT = Path(__file__).resolve().parents[1]
# Make src importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make the tests folder importable for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker's rules for choosing how a cut section starts (copy, lead-in, recompress, keyframe).
import exact_starts as rules
# Shared helpers that generate clips.
import media_fixtures as media
# Helper that makes a television transport stream (.ts).
import broadcast_fixtures as fixtures
# The remux worker, whose answers the Swift player copy is compared against.
import remux_helper as worker
# Reuses the case table and packet list from the exact-start tests, so both stay in step.
from test_exact_starts import EXACT_START_CASES, PACKETS

# ffmpeg from PATH, or None; used for the class skip guards and to build clips.
FFMPEG = shutil.which('ffmpeg')


# Helper: returns the full command line of a process id (empty if it has gone), via ps.
# Input: pid as text. Side effect: runs /bin/ps.
def command_of(pid):
    # -o command= prints just the command with no header; strip() removes the trailing newline.
    return subprocess.run(['/bin/ps', '-o', 'command=', '-p', pid], capture_output=True, text=True).stdout.strip()


# Protects: the trim player (src/apple/TrimPlayer.swift) ends every FFmpeg process it starts when
# stopping, switching clips, closing or quitting. A failure means leaked ffmpeg processes keep
# running and use CPU after the player is gone. The Swift code is compiled with a small check
# program and run for real, but no window opens. Skipped without swiftc, ffmpeg and ffprobe.
@unittest.skipUnless(FFMPEG and shutil.which('ffprobe') and shutil.which('swiftc'),
                     'swiftc, ffmpeg and ffprobe are needed')
# Test class: the Trim player program.
class TrimPlayerProcessTests(unittest.TestCase):
    @classmethod
    # Compiles the Swift check program once and makes three clips: two real files and a
    # never-ending named pipe (FIFO) that stands in for a live source.
    def setUpClass(cls):
        # A self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Resolved path (macOS /var is a link to /private/var), so process command lines compare equal later.
        cls.folder = Path(folder.name).resolve()
        # Where the compiled check program goes.
        cls.program = cls.folder / 'trim-player-check'
        # Compile TrimPlayer.swift, its two helper sources and the check program into one executable with swiftc
        # (timeout 300 s; check=True raises if compilation fails; output is captured, not shown).
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(ROOT / 'src/apple/TrimPlayer.swift'), str(ROOT / 'src/apple/FFmpegSide.swift'), str(ROOT / 'src/apple/ResizableSheet.swift'), str(ROOT / 'src/apple/SettingsStore.swift'), str(ROOT / 'src/apple/TrimText.swift'), str(ROOT / 'src/apple/KeptPart.swift'), str(ROOT / 'src/apple/ClipLengths.swift'), str(ROOT / 'src/apple/JoinClipRows.swift'), str(ROOT / 'tests/trim_player_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)
        # Unpack three file names in the folder: two normal clips and one for the pipe.
        one, two, endless = (cls.folder / name for name in ('one.mp4', 'two.mp4', 'endless.mp4'))
        # Make a 40-second 640x360 MPEG-4 video with silent AAC stereo sound, large enough that the player's FFmpeg blocks on a full pipe, which is the state a leak would show.
        # Long and large enough that FFmpeg fills its pipe long before the clip ends.
        # Run FFmpeg to generate the first clip (test pattern picture plus silent sound), timeout 120 s.
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=40', '-f', 'lavfi',
                        '-i', 'anullsrc=r=48000:cl=stereo', '-t', '40', '-c:v', 'mpeg4', '-c:a', 'aac', str(one)],
                       check=True, timeout=120)
        # The second clip is a plain byte copy of the first.
        shutil.copyfile(one, two)
        # Create a named pipe: opening it for reading blocks until a writer appears, so it behaves like a source that never ends.
        os.mkfifo(endless)
        # The three clip names as text, the form the check program takes on its command line.
        cls.clips = [str(one), str(two), str(endless)]

    # Helper: runs the compiled check program on the three clips plus any extra argument.
    # Returns its standard output; fails the test (with the output) if the exit code is not 0.
    # Timeout 180 s.
    def check(self, *extra):
        # Start the program with the clips and extras, capturing its text output.
        result = subprocess.run([str(self.program), *self.clips, *extra], capture_output=True, text=True, timeout=180)
        # Exit code 0 means every internal check passed; otherwise show everything it printed.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Give the output to the caller.
        return result.stdout

    # Scenario: the check program stops, switches between clips and closes the player, then
    # checks that none of the ffmpeg processes it started survive. A failure means a leak.
    def test_stopping_switching_and_closing_leave_no_process(self):
        # The program prints PASSED only if all its checks held.
        self.assertIn('PASSED', self.check())

    # Scenario: a 3-second MPEG transport stream (a television recording) is opened by the
    # player, which must decode pictures (75 = 3 s at 25 fps). A failure means such recordings
    # no longer play in the trim player.
    def test_a_television_recording_opens_and_shows_pictures(self):
        # Path of the generated recording.
        recording = self.folder / 'recording.ts'
        # Generate a 3-second transport stream.
        fixtures.make_transport(recording, seconds=3)
        # Run the check program in 'television' mode: the recording twice plus the endless pipe as the third clip.
        result = subprocess.run([str(self.program), str(recording), str(recording), self.clips[2], 'television'],
                                # Capture text output; stop after 180 s.
                                capture_output=True, text=True, timeout=180)
        # Exit code 0 expected.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # All internal checks passed.
        self.assertIn('PASSED', result.stdout)
        # Exactly 75 pictures were decoded.
        self.assertIn('PICTURES 75', result.stdout)

    # Scenario: the program is told to quit while playing; it lists the process ids it started,
    # and after a second none may still be running on this test's files. A failure means
    # quitting the app leaves ffmpeg running in the background.
    def test_quitting_leaves_no_process(self):
        # Turn each output line 'KEY value' into a dictionary entry (padding a line with no value with an empty one).
        lines = dict((line.split(' ', 1) + [''])[:2] for line in self.check('quit').splitlines())
        # The process ids the player started, as text.
        started = lines['STARTED'].split()
        # At least three processes must have been started, or the test proves nothing.
        self.assertGreaterEqual(len(started), 3)
        # Give processes a moment to exit after the quit.
        time.sleep(1)
        # Keep the pids whose command line mentions this test's folder, so a reused pid of an unrelated program is never counted or killed.
        # Only a process still working on this test's own files counts, and only such a process is ended.
        # Survivors: started pids whose command still names a file in the folder.
        left = [pid for pid in started if str(self.folder) + '/' in command_of(pid)]
        # Clean up survivors so a failed test does not leave them running.
        for pid in left:
            # Force-kill the leftover process.
            os.kill(int(pid), signal.SIGKILL)
        # Nothing survived, and the player's own QUIT report lists no survivors either.
        self.assertEqual((left, lines['QUIT'].split()), ([], []))


# Protects: the trim player's own copy of the worker's rules for how a cut section will
# start (copy, keyframe, lead-in, recompress) gives the same answers as the Python worker.
# A failure means the player tells the user one start method while the job uses another.
# Skipped without swiftc, ffmpeg and ffprobe.
@unittest.skipUnless(FFMPEG and shutil.which('ffprobe') and shutil.which('swiftc'),
                     'swiftc, ffmpeg and ffprobe are needed')
class TrimPlayerStartTests(unittest.TestCase):
    """The trim player says how a section will start by its own copy of the worker's rules."""

    @classmethod
    # Compiles a second Swift check program (start_method_check.swift) once.
    def setUpClass(cls):
        # A self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Resolved path of the folder.
        cls.folder = Path(folder.name).resolve()
        # Where the compiled program goes.
        cls.program = cls.folder / 'start-method-check'
        # Compile the same player sources with start_method_check.swift (timeout 300 s; raises on failure).
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(ROOT / 'src/apple/TrimPlayer.swift'), str(ROOT / 'src/apple/FFmpegSide.swift'), str(ROOT / 'src/apple/ResizableSheet.swift'), str(ROOT / 'src/apple/SettingsStore.swift'), str(ROOT / 'src/apple/TrimText.swift'), str(ROOT / 'src/apple/KeptPart.swift'), str(ROOT / 'src/apple/ClipLengths.swift'), str(ROOT / 'src/apple/JoinClipRows.swift'), str(ROOT / 'tests/start_method_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)

    # Helper: gives the Swift program a JSON list of cases and returns its answers.
    # Input: mode ('table' or 'clips') and a list of cases. Output: a list of (method, message)
    # tuples, one per line the program printed (tab-separated). Fails the test if it exits non-zero.
    def player(self, mode, cases):
        # Path of the JSON file holding the cases.
        listed = self.folder / f'{mode}.json'
        # Write the cases as JSON text.
        listed.write_text(json.dumps(cases), encoding='utf-8')
        # Run the program with the mode and case file, capturing text output.
        result = subprocess.run([str(self.program), mode, str(listed)], capture_output=True, text=True, timeout=180)
        # Exit code 0 expected; otherwise show its output.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Split every output line at the first tab into a (method, message) pair.
        return [tuple(line.split('\t', 1)) for line in result.stdout.splitlines()]

    # Helper: converts the worker's start choice into the same (method, message) shape the
    # player prints. None or 'copy' means a plain copy with no message.
    def worker_says(self, choice):
        # No choice, or a plain copy...
        if choice is None or choice['method'] == 'copy':
            # ...is reported as 'copy' with no message.
            return 'copy', ''
        # Keyframe starts show only the name; other methods add the number of pictures they involve.
        method = choice['method'] if choice['method'] == 'keyframe' else f'{choice["method"]} {choice["frames"]}'
        # Pair the method text with the worker's user-facing message.
        return method, choice['message']

    # Scenario: run the shared table of start cases plus extras through the Python rules and
    # through the Swift player, and require identical answers for every case. A failure names
    # the differing case through subTest.
    def test_every_row_the_player_can_see_matches_the_worker(self):
        # Rows that depend on information the player does not have are left out (listed here).
        # Track pairing and the tools present are the worker's to know. No row's outcome as built depends on them
        # in a way the player shows, so those rows are left to the worker.
        # Keep table rows whose flags contain none of 'reordered', 'encoder' or 'appender' (set intersection must be empty).
        seen = [row for row in EXACT_START_CASES if not {'reordered', 'encoder', 'appender'} & set(row[3])]
        # Extra rows beyond the shared table.
        # And starts beyond the table: sound the join cannot line up, and a frame after the last keyframe.
        # Extra cases as (codec, pixel format, output type, flags, start frame, sound codec): ALAC sound in MP4 and a frame after the last keyframe in MKV...
        extra = [('hevc', 'yuv420p', '.mp4', {}, 17, 'alac'), ('hevc', 'yuv420p', '.mkv', {}, 37, None),
                 # ...and an H.264 start in MP4 at frame 21.
                 ('h264', 'yuv420p', '.mp4', {}, 21, None)]
        # Build full cases: table rows get start frame 17, no sound and 'later section' False; extras get 'later section' False appended.
        cases = [(*row[:4], 17, None, False) for row in seen] + [(*row, False) for row in extra]
        # PCM sound rule from #152: a first section may place it, a later one may not.
        # PCM sound can be placed in a first section only (#152).
        # Add PCM cases for MP4 and MKV, as first and later sections...
        cases += [('hevc', 'yuv420p', extension, {}, 17, 'pcm_s16le', later)
                  # ...every combination of the two outputs and the two section positions.
                  for extension in ('.mp4', '.mkv') for later in (False, True)]
        # Add MKV cases for other sound codecs.
        cases += [('hevc', 'yuv420p', '.mkv', {}, 17, sound, False) for sound in ('flac', 'vorbis', 'aac')]
        # Cut-end cases: an MKV recompression must run up to the next keyframe, so test ends before, at and after it.
        # Ends either side of the keyframe after the start, which an MKV re-compression has to reach.
        # Give every case so far an 'end' of None (no cut end).
        cases = [(*case, None) for case in cases]
        # Add MKV cases with end frames 18, 20, 21 and 30.
        cases += [('hevc', 'yuv420p', '.mkv', {}, 17, None, False, end) for end in (18, 20, 21, 30)]
        # rows are what the Swift program receives; wanted are the Python worker's answers.
        rows, wanted = [], []
        # Unpack each case into its eight fields.
        for codec, pixels, extension, flags, frame, sound, later, end in cases:
            # The row for Swift: output type without its leading dot...
            rows.append({'codec': codec, 'pixels': pixels, 'output': extension[1:], 'frame': frame,
                         # ...whether the video has B-frames and its field order (interlacing)...
                         'bFrames': 'has_b_frames' in flags, 'fieldOrder': flags.get('field_order'),
                         # ...the sound codec, section position and cut end...
                         'sound': sound, 'later': later, 'end': end,
                         # ...the user's start-method preference and the picture size, all optional.
                         'prefer': flags.get('prefer'), 'width': flags.get('width'), 'height': flags.get('height')})
            # The same case as an ffprobe-style video stream for the Python worker...
            video = {'codec_name': codec, 'pix_fmt': pixels,
                     # ...with the other flags merged in, but not 'prefer', which is passed separately.
                     **{key: value for key, value in flags.items() if key not in ('prefer',)}}
            # A minimal movie with an audio stream of this sound codec, or none.
            movie = {'streams': [{'codec_type': 'audio', 'codec_name': sound}] if sound else []}
            # Ask the worker whether the sound blocks a lead-in start for this section position.
            obstacle = worker.lead_in_obstacle(movie, int(later), None, False)
            # Ask the Python rules which start method applies, and store it in comparable form.
            wanted.append(self.worker_says(rules.choose_start_method(
                # Inputs: the video, output type, packet list, start time (frame minus one at 25 fps) and end time or None...
                video, extension, PACKETS, Fraction(frame - 1, 25), None if end is None else Fraction(end, 25),
                # ...the sound obstacles for lead-in and appending...
                obstacle=obstacle, append_obstacle=worker.append_obstacle([movie]),
                # ...and the preference, defaulting to automatic.
                prefer=flags.get('prefer', 'automatic'))))
        # Run the Swift copy over the same rows.
        answers = self.player('table', rows)
        # Same number of answers first, because zip() would silently stop at the shorter list.
        self.assertEqual(len(answers), len(wanted))   # zip(strict=True) needs Python 3.10
        # Walk the row, the Swift answer and the Python answer together.
        for row, found, expected in zip(rows, answers, wanted):
            # Name the failing case by all its fields.
            with self.subTest(**row):
                # Swift and Python must give the same method and message.
                self.assertEqual(found, expected)

    # Skipped unless both the H.264 and H.265 encoders exist.
    @unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265'), 'needs x264 and x265')
    # Scenario: five real generated clips (HEVC and H.264, with and without B-frames, and ALAC
    # sound) are each analysed for an MP4 and an MKV start at 1.459 s by both Python and Swift;
    # answers must match, and all of lead-in, recompress and keyframe must occur. A failure means
    # the player and worker read real files differently.
    def test_generated_clips_are_read_the_same_way_by_both(self):
        # Generate: HEVC without B-frames; HEVC with them (reordered pictures); H.264 MOV without them; H.264 MKV with them; and an ALAC-sound MKV.
        clips = [media.make_clip(self.folder / 'hevc-plain.mp4', media.HEVC, 0, b_frames=0),
                 media.make_clip(self.folder / 'hevc-reordered.mp4', media.HEVC, 1),
                 media.make_clip(self.folder / 'h264-plain.mov', media.H264, 2, b_frames=0),
                 media.make_clip(self.folder / 'h264-reordered.mkv', media.H264, 3),
                 media.make_clip(self.folder / 'flac-sound.mkv', media.H264, 4, b_frames=0, codec='alac')]
        # Cases for Swift and expected answers from Python.
        cases, wanted = [], []
        # Each clip...
        for clip in clips:
            # ...probed once by the worker.
            movie = worker.join_probe(clip)
            # ...against both output types.
            for extension in ('.mp4', '.mkv'):
                # A Swift case: file, start time in seconds and output type without its dot.
                cases.append([str(clip), '1.459', extension[1:]])
                # The worker's choice for the single clip with a start of 1.459 s and no end, taking the first result.
                choice = worker.join_start_choices([clip], [movie], [(Fraction('1.459'), None)], extension, False)[0]
                # Store it in comparable form.
                wanted.append(self.worker_says(choice))
        # Run the Swift copy on the real files.
        found = self.player('clips', cases)
        # Same count, since zip() would hide a missing answer.
        self.assertEqual(len(found), len(wanted))   # zip(strict=True) needs Python 3.10
        # Compare case by case.
        for case, got, expected in zip(cases, found, wanted):
            # Name the failing clip and output type.
            with self.subTest(clip=Path(case[0]).name, output=case[2]):
                # Both must agree.
                self.assertEqual(got, expected)
        # Guard against a vacuous pass: the set of method names seen must be exactly these three.
        self.assertEqual({method.split()[0] for method, _ in found}, {'lead-in', 'recompress', 'keyframe'})


# Allows running this file directly.
if __name__ == '__main__':
    # Run the tests.
    unittest.main()
