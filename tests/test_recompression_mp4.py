# Join generated HEVC clips into MP4 and MOV with sections that start by lossless re-compression (#65, D-050).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: these tests prove that when a trimmed section of an HEVC clip is joined into an MP4 or MOV file, the
# section can start on the exact picture the user chose (not the nearest earlier keyframe) by re-compressing only
# the first few pictures losslessly. They also prove the fall-back chain (re-compressed start, then hidden lead-in,
# then keyframe), the disk-space check, the estimate, and that stopping a job leaves nothing behind. It leans on the
# clip builders in test_exact_sections.py and the Apple decode helper in apple_check.py.

"""Package P11b of docs/plans/run-plan.md. Each joined file is compared with its sources: the hash and time of every
picture (FFmpeg), the sound packets and where they sit against the pictures, and Apple's decoder's pictures against
its pictures of the sources' own files. Nothing is played. The media tests need FFmpeg with x265, MKVToolNix and
swiftc and are skipped without them.
"""
# Fraction gives exact rational numbers so picture times are compared without floating-point rounding error.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
from fractions import Fraction
# json.dumps turns the job dictionary into the text the worker takes on its command line.
import json
# os gives environment variables and process signalling.
import os
# Path gives object-style file paths.
from pathlib import Path
# signal names SIGTERM and SIGKILL for the stop test.
import signal
# subprocess runs FFmpeg, the Swift compiler and the worker as separate programs.
import subprocess
# sys.executable is the Python used to start the worker in the stop test; sys.path is extended below.
import sys
# tempfile provides throw-away folders so generated media never lands in the repository.
import tempfile
# time provides sleeping and a monotonic clock for the wait-for-encoder loop.
import time
# unittest is the standard test framework.
import unittest
# patch temporarily replaces worker functions or environment values with test doubles.
from unittest.mock import patch

# Put src/ first so the worker modules import from the repository, not an installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path so sibling test helper modules import by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# apple_check decodes files with Apple's own decoder (through a small Swift helper) for the cross-check.
import apple_check
# exact_starts is the worker module that decides how many pictures a re-compressed start may cover.
import exact_starts
# lead_in_checks is the worker module that verifies hidden lead-ins and Apple decoding.
import lead_in_checks
# The worker module itself, imported under a short name; its functions are exercised and patched below.
import remux_helper as worker
# Clip and comparison helpers shared with the exact-sections tests; READY says x265, MKVToolNix and ffprobe exist.
from test_exact_sections import READY, copy, make, pictures, sections_joined

# Largest allowed gap, in seconds as an exact fraction (4 ms), between sound timing in the output and the source.
TOLERANCE = Fraction(4, 1000)


# Class: the end-to-end MP4/MOV tests for re-compressed section starts (#65, D-050). They protect the promise that
# a section starting at a chosen picture shows exactly that picture, with sound still lined up, in both FFmpeg's and
# Apple's decoders, and that failures degrade step by step instead of producing a wrong file. Skipped when the
# encoder, MKVToolNix or swiftc is missing.
@unittest.skipUnless(READY and apple_check.SWIFTC, 'needs FFmpeg with x265, MKVToolNix and swiftc')
class Mp4Tests(unittest.TestCase):
    # Runs once before all tests: makes one scratch folder and compiles the Apple decode helper into it, so each
    # test can point the worker at it. A failure here (compile error) makes every test in the class error out.
    @classmethod
    def setUpClass(cls):
        # A temporary folder object whose cleanup runs after the class finishes.
        folder = tempfile.TemporaryDirectory()
        # addClassCleanup guarantees deletion even if setUpClass fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path on the class so every test shares it.
        cls.folder = Path(folder.name)
        # Where the compiled decode helper program will live.
        cls.helper = cls.folder / 'AppleDecodeCheck'
        # Compile the worker's Swift decode-check source into the helper; check=True raises if swiftc fails.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        # The module cache is private to the folder so the user's real cache is untouched.
                        str(cls.folder / 'cache'), str(Path(worker.__file__).resolve().parent.parent / 'apple' / 'apple_decode_check.swift'),
                        # -o names the output program.
                        '-o', str(cls.helper)), check=True, capture_output=True)

    # Helper: makes two HEVC clips (0.mp4 and 1.mp4, different colours and noise) in a fresh sub-folder, plus an MKV
    # copy of the first. Returns (first, second, third). Extra keyword options go to the clip builder (pixel format etc.).
    def clips(self, name, **options):
        # A new folder per scenario keeps files from different tests apart.
        folder = self.folder / name
        # mkdir without exist_ok fails loudly if a name is reused by mistake.
        folder.mkdir()
        # Generator unpacked into two names: the seed (n) makes the clips differ.
        first, second = (make(folder / f'{n}.mp4', n, **options) for n in range(2))
        # The third source is a stream copy of the first in Matroska, to test a different container as a source.
        return first, second, copy(first, folder / '0.mkv')

    # Helper: runs the worker's join with the Apple decode helper switched on through the environment. Returns the
    # worker's printed messages as text. Extra keyword arguments extend the job (for example exactStarts settings).
    def join(self, chosen, output, **job):
        # patch.dict sets MEEDYA_APPLE_DECODE for the duration of the call only and restores the environment after.
        with patch.dict(os.environ, {'MEEDYA_APPLE_DECODE': str(self.helper)}):
            # job or None: an empty dict means "no extra job keys".
            return sections_joined(chosen, output, job or None)

    # Helper that does the main proof. For each section it checks the joined file's pictures (hash and time) and the
    # sound packets against the source clip the section was cut from. A failed assertion names the section number.
    def compare(self, output, chosen, pixels, originals):
        """Every picture and the sound of each section, against the source it was cut from."""
        # All pictures of the joined output, as (time, hash) pairs in display order.
        found = pictures(output, pixels)
        # Index 1 of read_clip_packets is the audio packet list of the output.
        sound = worker.read_clip_packets(output)[1]
        # position walks through the output's pictures; heard walks through its sound packets.
        position, heard = 0, 0
        # Pair each chosen section (source, first frame, last frame) with its original file.
        for number, ((source, start, end), original) in enumerate(zip(chosen, originals)):
            # Packet tables (video list, audio list) of the section's source file.
            table = worker.read_clip_packets(source)
            # Every picture of the source as it is shown.
            shown = pictures(source, pixels)
            # Frame numbers count from 1 in the job; convert to a 0-based list index (no start means the first).
            first = (start or 1) - 1
            # By default the section runs to the last picture of the source.
            last = len(shown)
            # With an end frame, work out which pictures the trim really keeps.
            if end:
                # Time of the end frame, from its frame number.
                _, until = worker.frame_range_times(table[0], None, worker.FrameNumber(end))
                # Ask the trim planner which video packets are kept up to that time.
                kept, _, _ = worker.plan_clip_trim(table, 0, None, until)
                # Presentation times of all video packets in display order.
                times = sorted(packet['pts'] for packet in table[0])
                # Index of the last displayed picture that is no later than the latest kept packet, plus one to make an end bound.
                last = max(i for i, t in enumerate(times) if t <= max(table[0][n]['pts'] for n in kept[0])) + 1
            # The pictures this section is expected to contribute.
            wanted = shown[first:last]
            # The same count of pictures taken from the output at the current position.
            got = found[position:position + len(wanted)]
            # Hashes (the picture content) must be identical, in order.
            self.assertEqual([h for _, h in got], [h for _, h in wanted], f'pictures of section {number + 1}')
            # Compare spacing, not absolute times: the section may start at a different time in the output.
            for (at, _), (source_at, _) in zip(got, wanted):
                # Times relative to the section's first picture must agree to within 3 ms.
                self.assertLess(abs((at - got[0][0]) - (source_at - wanted[0][0])), Fraction(3, 1000),
                                f'picture times of section {number + 1}')
            # The sound packets of the section are a run of the source's, and sit against its pictures as there.
            # Time of the chosen first picture in the source.
            chosen_time = shown[first][0]
            # The source's audio packets.
            track = table[1]
            # Indexes of audio packets that end after the chosen start (the first of these is the first one heard).
            lead = [i for i, packet in enumerate(track) if packet['pts'] + packet['duration'] > chosen_time]
            # Content hashes of every audio packet in the output.
            hashes = [packet['hash'] for packet in sound]
            # A run of 20 consecutive source packets from the first audible one: its fingerprint.
            run = [track[i]['hash'] for i in range(lead[0], lead[0] + 20)]
            # Find where that run starts in the output, searching only after the previous section's sound.
            at = next((i for i in range(heard, len(hashes)) if hashes[i:i + 20] == run), None)
            # None means the section's sound was changed or missing.
            self.assertIsNotNone(at, f'the sound of section {number + 1} is not a run of the source\'s sound')
            # The sound-to-picture offset in the output must equal the source's offset within TOLERANCE (4 ms).
            self.assertLess(abs((sound[at]['pts'] - got[0][0]) - (track[lead[0]]['pts'] - chosen_time)), TOLERANCE,
                            f'sound timing of section {number + 1}')
            # Next section's sound is searched after this run.
            heard = at + 20
            # Next section's pictures start after this section's.
            position += len(wanted)
        # Every output picture must belong to some section; extra pictures would be a bug.
        self.assertEqual(len(found), position)
        # Nothing is hidden: the edit lists only place the sections.
        self.assertEqual(sum(track['hidden'] for track in worker.picture_edits(output) or ()), 0)

    # Helper: proves Apple's decoder shows the same pictures for the joined output as for the same frames of the
    # sources' own files. A failure means the file plays differently in QuickTime-based players than in FFmpeg.
    def apple_same(self, output, chosen, originals):
        """Apple's decoder shows the pictures of the output as it shows the same ones of the sources' own files."""
        # Hashes of every picture Apple decodes from the joined file (index 0 is the picture list).
        after = [picture[1] for picture in apple_check.decode(output)[0]]
        # Expected hashes are built up section by section.
        before = []
        # Each section is (source, start frame, end frame); pair it with the original file to decode.
        for (_, start, end), original in zip(chosen, originals):
            # Apple's decode of the whole original.
            every = apple_check.decode(original)[0]
            # Default: section runs to the end of the original.
            last = len(every)
            # Same end-frame logic as compare(): find which pictures the trim keeps.
            if end:
                # Packet table of the original.
                table = worker.read_clip_packets(original)
                # Time of the end frame.
                _, until = worker.frame_range_times(table[0], None, worker.FrameNumber(end))
                # Which video packets the trim keeps up to that time.
                kept, _, _ = worker.plan_clip_trim(table, 0, None, until)
                # Presentation times in display order.
                times = sorted(packet['pts'] for packet in table[0])
                # Index just past the last kept displayed picture.
                last = max(i for i, t in enumerate(times) if t <= max(table[0][n]['pts'] for n in kept[0])) + 1
            # Add this section's expected picture hashes (frame numbers start at 1, list indexes at 0).
            before += [picture[1] for picture in every[(start or 1) - 1:last]]
        # The output's hashes must equal the concatenated expected hashes.
        self.assertEqual(after, before)

    # Scenario: join three sections (a start-only cut and two start-and-end cuts) from 8-bit and 10-bit HEVC into
    # both MP4 and MOV. Expects each section to be re-compressed and to match its original exactly, in FFmpeg and
    # in Apple's decoder. A failure means exact starts broke for that pixel format or container.
    def test_hevc_joins_into_mp4_and_mov_start_exactly(self):
        # Both common bit depths: 8-bit and 10-bit little-endian.
        for pixels in ('yuv420p', 'yuv420p10le'):
            # Both Apple-style containers.
            for extension in ('mp4', 'mov'):
                # subTest reports each combination separately instead of stopping at the first failure.
                with self.subTest(pixels=pixels, output=extension):
                    # Build the sources for this combination in its own folder.
                    first, second, third = self.clips(f'{pixels}-{extension}', pixels=pixels)
                    # Sections: (source, first frame, last frame); None as end means "to the end of the clip".
                    chosen = [(first, 13, None), (second, 40, 83), (third, 62, 90)]
                    # The MKV copy has the same pictures as the first MP4, so it is compared with the first.
                    originals = [first, second, first]
                    # Output file next to the sources.
                    output = first.parent / f'joined.{extension}'
                    # Run the join and capture the worker's messages.
                    text = self.join(chosen, output)
                    # One success message per section: all three re-compressed starts matched.
                    self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), 3,
                                     # On failure, show the last 3000 characters of output.
                                     text[-3000:])
                    # The Apple cross-check message must appear too.
                    self.assertIn('FFmpeg and Apple\'s decoder show the original pictures', text)
                    # No section may report an unfinished check.
                    self.assertNotIn('could not be', text)
                    # Full picture and sound comparison against the sources.
                    self.compare(output, chosen, pixels, originals)
                    # And the same comparison in Apple's decoder.
                    self.apple_same(output, chosen, originals)

    # Helper: total number of pictures hidden by edit lists in a file (a hidden lead-in is part of the video track
    # that is skipped on playback); picture_edits can return None, so `or ()` treats that as no tracks.
    def hidden(self, output):
        # Sum the 'hidden' count of each video track.
        return sum(track['hidden'] for track in worker.picture_edits(output) or ())

    # Helper: makes two clips without B-frames (so hidden lead-ins are possible) and the path of the output file.
    def pair(self, name, extension='mp4', **options):
        # Without B-frames, so that a hidden lead-in is possible (it is not for video with them, notice K).
        first, second, _ = self.clips(name, **{'extra': ':bframes=0', **options})
        # The output lives beside the sources; the extension picks MP4 or MOV.
        return first, second, first.parent / f'joined.{extension}'

    # Scenario: one section only, cut from frame 27 to 90, joined into MP4 and MOV. Expects the exact start with
    # one re-compression. A failure means single-section jobs (no earlier section to anchor on) lost exactness.
    def test_one_section_alone_starts_exactly(self):
        # Only the second clip is used, but both are built by the helper.
        first, second, _ = self.clips('single')
        # Check both output containers.
        for extension in ('mp4', 'mov'):
            # Report each container separately.
            with self.subTest(output=extension):
                # Output next to the sources.
                output = first.parent / f'single.{extension}'
                # Join just one section: frames 27 to 90 of the second clip.
                text = self.join([(second, 27, 90)], output)
                # Exactly one section, so exactly one success message.
                self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), 1)
                # Compare pictures and sound with the source.
                self.compare(output, [(second, 27, 90)], 'yuv420p', [second])
                # Compare with Apple's decoder too.
                self.apple_same(output, [(second, 27, 90)], [second])

    # Scenario: force the lossless check to fail, then also the lead-in check. Expects the worker to try again
    # with a hidden lead-in (attempt 2), and then with plain keyframe starts (attempt 3), cleaning up each time.
    # A failure means the fall-back chain stopped, took the wrong step, or left temporary folders behind.
    def test_a_check_that_fails_gives_way_to_a_hidden_lead_in_and_then_to_the_keyframe(self):
        # Clips without B-frames so a lead-in is possible.
        first, second, output = self.pair('chain')
        # Two sections: the first starts at picture 13, the second spans pictures 40 to 83.
        chosen = [(first, 13, None), (second, 40, 83)]
        # A normal join first; the text is not inspected, only that nothing is hidden.
        text = self.join(chosen, output)
        # A re-compressed start hides no pictures.
        self.assertEqual(self.hidden(output), 0)
        # Re-compression fails its check: the whole join is made again with a hidden lead-in.
        failing = lead_in_checks.CheckFailed('injected failure of the check')
        # Records (attempt folder name, methods used) for every build_join call.
        attempts = []
        # Keep the real build_join so the wrapper can still call it.
        real = worker.build_join

        # Wrapper with the same parameters as build_join: note the attempt, then do the real work.
        def build(sources, movies, trims, methods, folder, plan, early):
            # Remember which attempt folder and which start methods were used.
            attempts.append((folder.name, list(methods)))
            # Delegate to the real function so the result is genuine.
            return real(sources, movies, trims, methods, folder, plan, early)

        # Output for the second join.
        again = first.parent / 'again.mp4'
        # Make the re-compression check always raise, and route build_join through the recording wrapper.
        with patch.object(worker, 'check_recompressions', side_effect=failing), patch.object(worker, 'build_join', build):
            # Join again under those faults.
            text = self.join(chosen, again)
        # Two attempts: the first with re-compression (failed check), the second with a lead-in.
        self.assertEqual([name for name, _ in attempts], ['attempt-1', 'attempt-2'], text[-2500:])
        # In attempt 2 the second section (index 1 onward) uses a lead-in.
        self.assertEqual(attempts[1][1][1:], ['lead-in'])
        # The user-facing message announcing a hidden lead-in.
        self.assertIn('a hidden lead-in of', text)
        # A lead-in means some pictures are hidden by the edit list.
        self.assertGreater(self.hidden(again), 0)
        # Temporary working folders (named .meedya-join-*) must be gone.
        self.assertFalse(list(first.parent.glob('.meedya-join-*')))
        # Both fail: the third attempt starts each section at its keyframe, and hides nothing.
        # Reset the attempt record.
        attempts.clear()
        # Output for the third join.
        last = first.parent / 'last.mp4'
        # Also make the lead-in check fail.
        broken = patch.object(worker, 'check_lead_ins', side_effect=lead_in_checks.CheckFailed('injected again'))
        # Both checks fail; build_join still records attempts. The line continues with a backslash, so the comment is above.
        with patch.object(worker, 'check_recompressions', side_effect=failing), broken, \
                patch.object(worker, 'build_join', build):
            # Join a third time.
            text = self.join(chosen, last)
        # Three attempts this time.
        self.assertEqual([name for name, _ in attempts], ['attempt-1', 'attempt-2', 'attempt-3'], text[-2500:])
        # The last attempt uses keyframe starts for both sections.
        self.assertEqual(attempts[2][1], ['keyframe', 'keyframe'])
        # Keyframe starts hide nothing.
        self.assertEqual(self.hidden(last), 0)
        # The log says the section starts early, at a keyframe (the worker's wording is "starts N frame(s) early, at keyframe M").
        self.assertIn('at keyframe', text)
        # No leftover temporary folders.
        self.assertFalse(list(first.parent.glob('.meedya-join-*')))

    # Scenario: clips WITH B-frames (the default builder) and a failing re-compression check. Expects the worker
    # to go straight to keyframe starts with an explanation, because a hidden lead-in is not possible with B-frames.
    # A failure means such video gets a wrong lead-in or no explanation.
    def test_video_with_b_frames_has_no_lead_in_to_fall_back_on(self):
        # Default clips have B-frames.
        first, second, _ = self.clips('bframes')
        # Output file.
        output = first.parent / 'bframes.mp4'
        # Same two sections as other tests.
        chosen = [(first, 13, None), (second, 40, 83)]
        # Make the check always fail.
        with patch.object(worker, 'check_recompressions', side_effect=lead_in_checks.CheckFailed('injected')):
            # Join under that fault.
            text = self.join(chosen, output)
        # Keyframe starts hide nothing.
        self.assertEqual(self.hidden(output), 0)
        # The message tells the user why each section starts at its keyframe.
        self.assertIn('so every such section starts at its keyframe', text)

    # Scenario: the re-compression of a section itself raises an error (not just its check). Expects the worker to
    # switch that section to a lead-in in the same pass, without restarting the whole join. A failure means one bad
    # cut aborts or restarts the job.
    def test_a_cut_that_fails_gives_way_to_a_lead_in_on_its_own(self):
        # No B-frames, so the lead-in is available.
        first, second, output = self.pair('cut')
        # Two sections.
        chosen = [(first, 13, None), (second, 40, 83)]
        # Keep the real cutter and a list of the methods requested.
        real, methods = worker.trim_join_clip, []

        # Wrapper: records the method; fails only when it is re-compression.
        def cut(*arguments, **named):
            # The method keyword says how the section is being started.
            methods.append(named['method'])
            # Simulate a failed re-compression.
            if named['method'] == 'recompress':
                raise ValueError('injected cut failure')
            # Every other method runs for real.
            return real(*arguments, **named)

        # Route the worker's cutter through the wrapper.
        with patch.object(worker, 'trim_join_clip', cut):
            # Join with the injected fault.
            text = self.join(chosen, output)
        # The lead-in message shows the fall-back happened.
        self.assertIn('hidden lead-in of', text)
        # And the lead-in hides some pictures.
        self.assertGreater(self.hidden(output), 0)
        # The cutter was in fact asked for a lead-in.
        self.assertIn('lead-in', methods)
        # No whole-join retry message: the fall-back was local.
        self.assertNotIn('Joining again', text)

    # Scenario: the first attempt fails in track pairing (after a re-compressed start was used). Expects one
    # retry a step down the chain (a lead-in), a finished output and no leftovers. A failure means errors in the
    # later stage are not retried.
    def test_a_failure_in_track_pairing_with_a_re_compressed_start_is_retried_at_keyframes(self):
        # No B-frames so the lead-in step exists.
        first, second, output = self.pair('pairing')
        # Two sections.
        chosen = [(first, 13, None), (second, 40, 83)]
        # Keep the real functions; failed counts build_join calls.
        real, built, failed = worker.align_join_tracks, worker.build_join, []

        # Wrapper: counts each call, then builds for real.
        def build(*arguments):
            # Append the previous length so the list becomes [0], [0, 1], ...
            failed.append(len(failed))
            # Run the real builder.
            return built(*arguments)

        # Wrapper for track pairing that raises once.
        def align(*arguments, **options):
            # Only in the first attempt's track pairing, which comes after build_join starts.
            if failed == [0] and not getattr(align, 'done', False):
                # Remember the failure was injected, so a later call works.
                align.done = True
                # The injected error text is looked for in the output below.
                raise RuntimeError('injected pairing failure')
            # Later calls run for real.
            return real(*arguments, **options)

        # Route both functions through their wrappers.
        with patch.object(worker, 'align_join_tracks', align), patch.object(worker, 'build_join', build):
            # Join with the fault in place.
            text = self.join(chosen, output)
        # The retry produced the file.
        self.assertTrue(output.exists(), text[-2000:])
        # The worker reported the original error.
        self.assertIn('injected pairing failure', text)
        # And announced the second try.
        self.assertIn('Joining again', text)
        # One step down the chain: a hidden lead-in, since there is one.
        self.assertGreater(self.hidden(output), 0)
        # Nothing temporary is left behind.
        self.assertEqual(list(first.parent.glob('.meedya-join-*')), [])

    # Scenario: pretend the disk has 1 byte free. Expects the worker to refuse before making anything, and then to
    # succeed once space is back. A failure means a join can fill the disk or leave half-made files.
    def test_not_enough_room_stops_a_join_before_anything_is_made(self):
        # Clips and output path.
        first, second, output = self.pair('room')
        # Two sections.
        chosen = [(first, 13, None), (second, 40, 83)]
        # A fake disk-usage result type whose class attribute free is 1 byte.
        room = type('Room', (), {'free': 1})
        # Patch shutil.disk_usage and expect the worker's failure (turned into AssertionError by the helper).
        with patch.object(worker.shutil, 'disk_usage', return_value=room), self.assertRaises(AssertionError) as error:
            # Attempt the join under the fake shortage.
            self.join(chosen, output)
        # The error message mentions the shortage.
        self.assertIn('Not enough free space', str(error.exception))
        # No output file was created.
        self.assertFalse(output.exists())
        # No working folders or files with the app's prefix remain.
        self.assertEqual(list(first.parent.glob('.meedya-*')), [])
        # The same join, with room, is made, so the refusal was about room and nothing else.
        self.join(chosen, output)
        # Now the file exists.
        self.assertTrue(output.exists())

    # Scenario: ask for the disk estimate of re-compressing 10 pictures of a 1080p 10-bit HEVC video. Expects the
    # estimate to equal exact_starts.run_bytes and to be larger than 3 bytes per pixel per picture. A failure means
    # the free-space check would under-estimate and let a join start that cannot finish.
    def test_the_estimate_counts_a_re_compressed_start(self):
        # A minimal ffprobe-like description of one video stream.
        movie = {'streams': [{'codec_type': 'video', 'codec_name': 'hevc', 'width': 1920, 'height': 1080,
                              'pix_fmt': 'yuv420p10le', 'disposition': {}}]}
        # The worker's estimate must come from the same rule as exact_starts.
        self.assertEqual(worker.recompression_bytes(movie, 10), exact_starts.run_bytes(movie['streams'][0], 10))
        # Lower bound: 10 pictures of 1920x1080 pixels at 3 bytes each.
        self.assertGreater(worker.recompression_bytes(movie, 10), 10 * 1920 * 1080 * 3)

    # Scenario: a Stop request (job_control.Cancelled) arrives inside each of the two checks in turn. Expects the
    # cancellation to propagate, with no output and no temporary files. A failure means Stop leaves debris.
    def test_stop_leaves_nothing_behind(self):
        # Clips and output path.
        first, second, output = self.pair('stop')
        # The two checks that can be running when the user presses Stop.
        for name in ('check_recompressions', 'check_apple_runs'):
            # Each check separately.
            with self.subTest(stopped_in=name):
                # check_apple_runs lives in lead_in_checks, the other in the worker.
                target = worker if name == 'check_recompressions' else lead_in_checks
                # Replace the check with one that raises Cancelled; the continuation backslash forces the comment above.
                with patch.object(target, name, side_effect=worker.job_control.Cancelled()), \
                        self.assertRaises(worker.job_control.Cancelled):
                    # Run the join; it must stop with Cancelled.
                    self.join([(first, 13, None), (second, 40, 83)], output)
                # No output file.
                self.assertFalse(output.exists())
                # No temporary files.
                self.assertEqual(list(first.parent.glob('.meedya-*')), [])

    # Scenario: start the real worker as a separate process on a long 1080p clip, wait until its x265 encoder is
    # running, then send SIGTERM. Expects exit status 130 (stopped by the user), the encoder process gone, no
    # processes left in the group and an empty output folder. A failure means Stop can leave an encoder running
    # at full CPU or half-written files.
    def test_stop_during_encoding_in_mp4_ends_the_encoder_and_leaves_nothing(self):
        # Imported here because only this test needs it.
        import media_fixtures as media
        # A scratch folder for the source, the fake HOME and the output.
        with tempfile.TemporaryDirectory() as held:
            # resolve() so paths are the real ones.
            folder = Path(held).resolve()
            # A 12-second source, long enough that encoding is still running when Stop arrives.
            source = folder / 'long.mp4'
            # Build it with FFmpeg: 1080p test pattern, 25 fps, x265 ultrafast with a long keyframe gap (290).
            subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                            'testsrc2=s=1920x1080:r=25:d=12', '-vf', 'format=yuv420p', '-c:v', 'libx265', '-preset',
                            'ultrafast', '-x265-params', 'log-level=none:keyint=290:min-keyint=290:scenecut=0',
                            # hvc1 is the sample-entry tag Apple players expect for HEVC in MP4.
                            '-tag:v', 'hvc1', source], check=True, capture_output=True, timeout=120)
            # Scratch HOME for the worker and a separate output folder.
            home, out = folder / 'home', folder / 'out'
            # Create the fake HOME.
            home.mkdir()
            # Create the output folder.
            out.mkdir()
            # The job: one source trimmed to start at frame 2, forcing the re-compress method for MP4.
            job = {'sources': [str(source)], 'destination': str(out / 'joined.mp4'),
                   'trims': [{'start': '2', 'unit': 'frames'}], 'exactStarts': {'mp4': 'recompress'}}
            # File that receives everything the worker prints.
            printed = folder / 'printed.txt'
            # Open it for writing so the child's output can be redirected to it.
            with printed.open('w') as log:
                # Start the worker in its own session (own process group) so killpg can reach all its children.
                process = subprocess.Popen([sys.executable, '-B', str(Path(worker.__file__)), '--join',
                                            # The job is passed as JSON on the command line.
                                            json.dumps(job)], stdout=log, stderr=subprocess.STDOUT,
                                           env=dict(os.environ, HOME=str(home)), start_new_session=True)
            # try/finally guarantees the worker never outlives the test.
            try:
                # Poll for up to 120 s for the x265 encoder process to appear.
                encoder, deadline = None, time.monotonic() + 120
                # Loop until found, timed out, or the worker has already exited.
                while encoder is None and time.monotonic() < deadline and process.poll() is None:
                    # pgrep searches the worker's process group (-g) for a command line containing c:v libx265.
                    found = subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid), '-f', 'c:v libx265'],
                                           capture_output=True, text=True).stdout.split()
                    # Take the first matching process id, if any.
                    encoder = int(found[0]) if found else None
                    # Short pause so the loop does not spin.
                    time.sleep(0.05)
                # If no encoder showed up, show the worker's output to explain why.
                self.assertIsNotNone(encoder, printed.read_text()[-2000:])
                # Let the encoder run for a moment so Stop arrives mid-encode.
                time.sleep(0.5)
                # SIGTERM is the polite stop the app sends.
                os.kill(process.pid, signal.SIGTERM)
                # Wait up to a minute for the worker to finish cleaning up; the value is its exit status.
                status = process.wait(timeout=60)
            finally:
                # If the worker is still alive (the test failed), kill its whole group so no process is left running.
                if process.poll() is None:
                    # SIGKILL cannot be ignored.
                    os.killpg(process.pid, signal.SIGKILL)
                    # Reap the process to avoid a zombie.
                    process.wait()
            # 130 is the worker's agreed exit status for "stopped by the user".
            self.assertEqual(status, 130, printed.read_text()[-2000:])
            # Signal 0 only tests existence: the encoder must be gone, so ProcessLookupError is expected.
            with self.assertRaises(ProcessLookupError):
                os.kill(encoder, 0)
            # No process may remain in the worker's process group (empty pgrep output).
            self.assertEqual(subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid)],
                                            capture_output=True).stdout, b'')
            # The output folder must be empty: no partial file.
            self.assertEqual(list(out.iterdir()), [])

    # Scenario: the user's start-method setting (lead-in, keyframe, automatic) and a per-section override change
    # what the worker does. Expects lead-in to hide pictures, keyframe to say it was asked for, automatic to
    # re-compress both sections, one section's own choice to beat the setting, an unknown method name to be
    # rejected, and a method MKV cannot offer to fall to keyframe. A failure means user settings are ignored.
    def test_settings_and_a_sections_own_choice_change_the_method(self):
        # Without B-frames so every method, including lead-in, is possible.
        first, second, _ = self.clips('asked', extra=':bframes=0')
        # Two sections.
        chosen = [(first, 13, None), (second, 40, 83)]
        # Tuples of (name, job settings, whether pictures should be hidden).
        cases = (('lead-in', {'exactStarts': {'mp4': 'lead-in'}}, True),
                 ('keyframe', {'exactStarts': {'mp4': 'keyframe'}}, False),
                 ('automatic', {'exactStarts': {'mp4': 'automatic'}}, False))
        # Run each setting.
        for name, job, hides in cases:
            # Report each separately.
            with self.subTest(setting=name):
                # One output file per setting.
                output = first.parent / f'asked-{name}.mp4'
                # ** unpacks the settings dictionary into keyword arguments for join().
                text = self.join(chosen, output, **job)
                # Hidden pictures exist exactly when the setting is lead-in.
                self.assertEqual(self.hidden(output) > 0, hides)
                # Keyframe setting must be acknowledged to the user.
                if name == 'keyframe':
                    # The message names the user's request.
                    self.assertIn('You asked for sections to start at a keyframe', text)
                # Automatic should try re-compression for both sections.
                if name == 'automatic':
                    # Two success messages, one per section.
                    self.assertEqual(text.count('the re-compressed pictures match'), 2)
        # One section's own choice beats the setting; the other keeps it.
        # Output for the per-section test.
        output = first.parent / 'asked-own.mp4'
        # Section 1 asks for keyframe itself; section 2 says nothing and follows the setting.
        trims = [{'start': '13', 'unit': 'frames', 'method': 'keyframe'},
                 {'start': '40', 'end': '83', 'unit': 'frames'}]
        # Switch on the Apple decode helper as join() does, but call sections_joined directly to pass trims.
        with patch.dict(os.environ, {'MEEDYA_APPLE_DECODE': str(self.helper)}):
            # Passing trims overrides the ones sections_joined builds from chosen.
            text = sections_joined(chosen, output, {'trims': trims})
        # Only the second section was re-compressed.
        self.assertEqual(text.count('the re-compressed pictures match'), 1)
        # The first section's keyframe choice is reported.
        self.assertIn('You asked for sections to start at a keyframe', text)
        # An unrecognised method name must be refused with a clear error.
        with self.assertRaisesRegex(ValueError, 'is not one this app knows'):
            # Arguments: the job, the section number and the output extension.
            worker.start_preference({'trims': [{'method': 'sideways'}]}, 0, '.mp4')
        # A choice that MKV cannot offer gives way to the next in the chain.
        self.assertEqual(worker.start_preference({'exactStarts': {'mkv': 'keyframe'}}, 0, '.mkv'), 'keyframe')

    # Scenario: lower the longest allowed re-compressed run (MAX_RUN_PICTURES) to 3 pictures, so a 13-picture run
    # is too long. Expects the worker to say so and fall back to a hidden lead-in. A failure means the size limit
    # is not enforced and a very long re-compression could be started.
    def test_a_run_longer_than_the_limit_is_hidden_in_a_lead_in(self):
        # No B-frames so the lead-in is possible.
        first, second, output = self.pair('long')
        # Temporarily set the module's limit to 3 pictures.
        with patch.object(exact_starts, 'MAX_RUN_PICTURES', 3):
            # Join the usual two sections under that limit.
            text = self.join([(first, 13, None), (second, 40, 83)], output)
        # The message names the reason and the picture count (13 for the first section).
        self.assertIn('a re-compressed start was not used, because 13 pictures would be re-compressed', text)
        # The fall-back lead-in hides pictures.
        self.assertGreater(self.hidden(output), 0)


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
