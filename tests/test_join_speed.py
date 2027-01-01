# Join speed (#188, docs/plans/issues-187-196.md B2): hash only what is copied, cut by seeking, MKVToolNix passthrough.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: these tests run the real join path (remux_helper.run_join_job) on small generated clips and prove the
# speed work of #188 does not change the output. Three ideas are checked: hash only the packets that are copied, cut a
# section by seeking instead of reading the whole file, and let MKVToolNix (mkvmerge) do the append when only delimiters
# or filler data differ. They need FFmpeg with libx264 and mkvmerge; without them every class here is skipped.
# Nothing here reads a recording that belongs to the owner: every clip is made by FFmpeg test sources.
"""Real FFmpeg and MKVToolNix on generated clips. Nothing here reads a recording of the owner's."""
# contextlib gives @contextmanager, which turns a generator function into a with-statement helper.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import contextlib
# Fraction keeps cut times exact (8 seconds is Fraction(8)), so no rounding error enters the comparisons.
from fractions import Fraction
# io.StringIO stands in for stdout so the printed progress text of a join can be read back.
import io
# json reads ffprobe's JSON answers (packet times and padding).
import json
# logging is used to listen for warnings from the worker's logger.
import logging
# os reads the MEEDYA_BIG_TESTS switch for the large-file test.
import os
# Path is the object-style file path used for every clip and folder.
from pathlib import Path
# shutil finds mkvmerge on the PATH, checks free disk space and deletes the scratch folder.
import shutil
# sys gives sys.path for imports and sys.stderr for the timing report.
import sys
# tempfile makes the scratch folder every test class works in.
import tempfile
# time.perf_counter measures how long the large joins take.
import time
# unittest is the standard test framework these classes use.
import unittest
# patch swaps worker functions for watching copies during a test and puts them back afterwards.
from unittest.mock import patch

# Make the project's src folder importable so remux_helper can be imported without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make this tests folder importable so media_fixtures (the clip-making helpers) can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# media_fixtures makes test clips and runs FFmpeg for the tests.
import media_fixtures as media
# remux_helper is the worker under test; it is imported under the short name `worker`.
import remux_helper as worker

# Test helper: a context manager that fails the enclosing test if the worker logs a warning.
# A warning from the worker means a fast path gave up and fell back to a slower one, which these tests treat as a fault.
@contextlib.contextmanager
def no_warnings(test, logger):
    """Fails the test when `logger` logs a warning inside the block (assertNoLogs needs Python 3.10; the app's Python is 3.9)."""
    # Collected warning records; filled by the handler below and compared with an empty list at the end.
    records = []

    # A tiny logging handler that only stores the records it is given, instead of printing them.
    class Collect(logging.Handler):
        # logging calls emit() once for each record that reaches this handler.
        def emit(self, record):
            # Keep the record so its message can be shown if the test fails.
            records.append(record)
    # Create the handler (warnings and above only) and remember the logger's own level so it can be restored.
    handler, before = Collect(level=logging.WARNING), logger.level
    # Attach the handler so the worker's warnings reach it.
    logger.addHandler(handler)
    # If the logger is set to a level above WARNING its warnings would be dropped before the handler sees them...
    if not logger.isEnabledFor(logging.WARNING):
        # ...so lower it to WARNING for the duration of the block.
        logger.setLevel(logging.WARNING)
    # try/finally: the cleanup below must happen even when the test body raises.
    try:
        # Hand control to the body of the with-statement.
        yield
    # finally always runs, whether the body finished or failed.
    finally:
        # Detach the handler so later tests do not feed it.
        logger.removeHandler(handler)
        # Put the logger's level back to what it was.
        logger.setLevel(before)
    # A passing test has no warning messages; comparing with [] prints the actual messages if there were any.
    test.assertEqual([record.getMessage() for record in records], [])


# True only when FFmpeg, mkvmerge and the libx264 encoder are all present; every class below skips itself otherwise.
READY = bool(media.FFMPEG) and bool(shutil.which('mkvmerge')) and media.has_encoder('libx264')


# Test helper: make a small H.264 clip (320x180, 30 frames a second, a key picture every 30 frames) at `path`.
# `number` varies the picture colour and noise seed so two clips differ; `extra` adds x264 options (for example aud=1 to
# add access unit delimiters, which are small marker units in the stream); `picture` is the FFmpeg test source; `sound`
# adds a mono AAC track; `sound_seconds` is how long that sound is (it defaults to `seconds`; a length that ends on a whole
# AAC frame gives a last sound packet with no end padding, see #364). Returns `path`. Side effect: runs FFmpeg and writes the file.
def make_h264(path, number=0, seconds=4, extra=(), picture='testsrc2', sound=True, sound_seconds=None):
    # The sound is as long as the picture unless the caller asks for another length.
    sound_seconds = seconds if sound_seconds is None else sound_seconds
    # Build the FFmpeg command: quiet, never read stdin, overwrite, and take the picture from a generated lavfi test source.
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'{picture}' + ('=s=320x180:r=30:d=' if picture == 'testsrc2' else ':s=320x180:r=30:d=') + f'{seconds}' + (f',hue=h={number * 67 % 360}' if picture == 'testsrc2' else '')]
    # Add a generated noise sound source as a second input when sound is wanted; the seed differs by clip so the sounds differ.
    if sound:
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={number + 11}:d={sound_seconds}']
    # Video options: libx264 with a fixed key-picture spacing (keyint=30, no scene-cut keys) so cut points are predictable.
    command += ['-c:v', 'libx264', '-x264-params', ':'.join(['keyint=30', 'min-keyint=30', 'scenecut=0', *extra])]
    # Audio is encoded as mono AAC only when a sound input was added.
    if sound:
        command += ['-c:a', 'aac', '-ac', '1']
    # Run FFmpeg; -fflags +bitexact keeps the output free of version strings so repeated runs give identical files.
    media.run(*command, '-fflags', '+bitexact', path)
    # Return the path so callers can build lists of clips in one expression.
    return path


# Test helper: the end padding (samples FFmpeg says to drop from the end) of the LAST sound packet of `path`, or 0 when there is
# none. Newer FFmpeg writes this padding when the sound does not end on a whole AAC frame; #364 is about what that does to a join.
def last_sound_padding(path):
    # Ask ffprobe for every sound packet with its side data, as JSON, so the last packet's own side data is read (not the first's).
    text = media.run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                     'packet=pts_time:packet_side_data=discard_padding', '-of', 'json', path).decode()
    # The packets in file order; a clip with no sound has none.
    packets = json.loads(text).get('packets', [])
    # No sound packets means no padding.
    if not packets:
        return 0
    # Only the discard_padding entry counts; the start-of-stream skip entry has no such key.
    return max([int(item.get('discard_padding', 0)) for item in packets[-1].get('side_data_list', [])] or [0])


# Test helper: how many packets of one kind ('a' sound, 'v' picture) `path` holds, counted by ffprobe.
def packet_count(path, kind):
    # One line per packet of the first stream of that kind.
    text = media.run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', f'{kind}:0', '-show_entries', 'packet=pts_time',
                     '-of', 'csv=p=0', path).decode()
    # Count the non-empty lines.
    return len([line for line in text.splitlines() if line.strip()])


# Test helper: asks the installed mkvmerge directly whether its 'copy packets unchanged' mode puts the second clip's pictures
# earlier than its normal mode does when `second` is appended to `first` (the #364 fault with end-padded sound).
# Returns True when the copy-mode start of the second clip is more than 1 ms earlier. Writes two files into `folder`.
def passthrough_misplaces(first, second, folder):
    # The first picture time of the second clip's part, for each of the two modes.
    starts = []
    # Normal mode, then copy-unchanged mode.
    for label, extra in (('normal', ()), ('copy', ('--engage', 'force_passthrough_packetizer'))):
        # Where this probe file goes.
        target = folder / f'probe-{label}.mkv'
        # Append the second clip to the first, quietly; run() raises if mkvmerge fails badly.
        media.run('mkvmerge', '-q', '--append-mode', 'file', *extra, '-o', target, first, f'+{second}')
        # Every picture packet in file order with its time.
        text = media.run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                         '-of', 'json', target).decode()
        # The times as exact fractions.
        times = [Fraction(item['pts_time']) for item in json.loads(text)['packets']]
        # The second clip's first picture is the packet right after the first clip's pictures.
        starts.append(times[packet_count(first, 'v')])
    # Misplaced when copy mode starts the second clip more than a thousandth of a second earlier.
    return starts[0] - starts[1] > Fraction(1, 1000)


# Shared base for the tests below: makes one scratch folder for each test class, deletes it afterwards, and provides
# join(), which runs a whole join job in-process and returns the output path and everything it printed.
# It protects against each class needing its own copy of this set-up, and skips the class when the tools are missing.
class Base(unittest.TestCase):
    # unittest calls this once before the first test in the class.
    @classmethod
    def setUpClass(cls):
        # Skip rather than fail when the tools are missing: the test machine simply cannot run these.
        if not READY:
            # Skipping is reported by unittest as 'skipped' with this reason, not as a failure.
            raise unittest.SkipTest('FFmpeg with x264 and MKVToolNix are needed')
        # A private scratch folder for this class; the prefix makes stray folders easy to spot.
        cls.folder = Path(tempfile.mkdtemp(prefix='meedya-speed-'))

    # unittest calls this once after the last test in the class.
    @classmethod
    def tearDownClass(cls):
        # Delete the scratch folder and everything in it; ignore_errors so a half-made folder cannot hide the real result.
        shutil.rmtree(cls.folder, ignore_errors=True)

    # Run a join of `clips` into `name` the way the app does and return (output path, text the job printed).
    # `trims` is an optional list of {'start','end'} sections, one for each clip. If the job exits with SystemExit
    # (the worker's way of reporting failure) the test fails and shows the last 3000 characters of its output.
    def join(self, clips, name, trims=None):
        # Where the joined file will be written, inside the scratch folder.
        output = self.folder / name
        # The job dictionary in the shape run_join_job expects: source paths and a destination, all as strings.
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        # Only add trims when some were given.
        if trims:
            # Trims go in the job under the same key the app uses.
            job['trims'] = trims
        # Replace the run-log start and close with stubs so no log file is written outside the scratch folder, and capture stdout.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            # The worker signals failure by calling sys.exit, which raises SystemExit; catch it so the failure becomes a test failure.
            try:
                # Run the join; this is the real code path including FFmpeg and mkvmerge.
                worker.run_join_job(job)
            # Catch the worker's exit.
            except SystemExit:
                # Fail with the tail of the output, which is where the worker's error message is.
                self.fail(printed.getvalue()[-3000:])
        # Hand back the file and the full printed text so tests can check both.
        return output, printed.getvalue()


# Tests of the quick cut (#188): cutting a section by seeking into the file instead of reading it all.
# They protect the promise that the quick cut gives exactly the same packets as the slow whole-file cut, and that the
# whole-file cut is still used whenever the quick cut cannot be trusted.
class QuickCutTests(Base):
    # Runs once for this class, after the base class has made the scratch folder.
    @classmethod
    def setUpClass(cls):
        # Let the base class set up the folder (and skip if tools are missing).
        super().setUpClass()
        # Make one 20 second clip of each container type; every test cuts from these, so they are made once, not per test.
        cls.clips = {ext: media.make_clip(cls.folder / f'long.{ext}', seconds=20) for ext in ('mkv', 'mp4')}

    # Test helper: cut seconds 8 to 12 of the `ext` clip, quickly (seeking) when `quick` is true, otherwise the whole-file way.
    # Returns (output path, list of tool commands the worker ran) so tests can check whether `-ss` (FFmpeg's seek option) was used.
    def cut(self, ext, quick):
        # The clip made in setUpClass for this container type.
        source = self.clips[ext]
        # A separate output folder for each combination so results do not overwrite each other.
        folder = self.folder / f'cut-{ext}-{quick}'
        # Every command the worker runs is recorded here.
        commands = []
        # Keep the real run function so the recording wrapper can still call it.
        real = worker.run

        # A wrapper with the same signature as worker.run that records the command and then runs it for real.
        def watched(*arguments, **keywords):
            # Record the arguments (the command line) of this call.
            commands.append(arguments)
            # Run the real command and pass its result back, so behaviour is unchanged.
            return real(*arguments, **keywords)

        # Swap the worker's run function for the recording wrapper while the cut happens.
        with patch.object(worker, 'run', watched):
            # Quick path: leave seek_window alone so the worker may seek.
            if quick:
                # Cut 8 s to 12 s; the helper join_probe describes the clip, and Fraction gives exact times.
                output, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(8), Fraction(12), folder)
            # Whole-file path:
            else:
                # Force seek_window to answer None, which means 'no safe window', so the worker reads the whole file.
                with patch.object(worker, 'seek_window', return_value=None):
                    # The same cut, now without seeking.
                    output, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(8), Fraction(12), folder)
        # Give the tests the output clip and the commands that made it.
        return output, commands

    # Scenario: cut the same section both ways for an MKV and an MP4 clip. A failure means the quick cut produced different
    # packets (picture data, times or order) from the slow cut, or did not seek, or the slow cut seeked when it should not.
    def test_the_quick_cut_makes_the_same_section_as_the_whole_file_cut(self):
        # Run the whole scenario for each container so a failure names which one.
        for ext in ('mkv', 'mp4'):
            # subTest reports each container separately instead of stopping at the first failure.
            with self.subTest(ext=ext):
                # The quick cut must not log warnings; a warning would mean it silently fell back.
                with no_warnings(self, worker.LOG):
                    # Quick cut, with the commands it ran.
                    quick, quick_commands = self.cut(ext, True)
                # Whole-file cut for comparison.
                whole, whole_commands = self.cut(ext, False)
                # The quick cut must really have used -ss; otherwise this test would compare two slow cuts.
                self.assertTrue(any('-ss' in command for command in quick_commands), 'the quick cut did not seek')
                # The whole-file cut must not have seeked.
                self.assertFalse(any('-ss' in command for command in whole_commands))
                # The packet tables (sizes, times, hashes) of both outputs must be identical.
                self.assertEqual(worker.read_clip_packets(quick), worker.read_clip_packets(whole))

    # Scenario: a clip whose first timestamp is 7.3 s (as television recordings and camera files often are) is cut at 8 s to 12 s.
    # A failure means the quick cut mishandles a non-zero start time (#205 item 2): it would seek to the wrong place or differ.
    def test_a_file_whose_first_time_is_not_zero_is_cut_the_quick_way_too(self):
        # Television recordings and many camera files start at a later time (#205 item 2).
        # Where the shifted copy will be written.
        offset = self.folder / 'offset.mkv'
        # Copy the clip without re-encoding but shift every timestamp by 7.3 s (-output_ts_offset).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clips['mkv'], '-c', 'copy',
                  '-output_ts_offset', '7.3', offset)
        # Check the shift really happened, within 0.05 s; otherwise this test proves nothing.
        self.assertAlmostEqual(float(worker.probe(offset)['format']['start_time']), 7.3, delta=0.05)
        # Register the shifted clip so self.cut() can find it by name.
        self.clips['offset'] = offset
        # The quick cut of the shifted clip must not warn.
        with no_warnings(self, worker.LOG):
            # Quick cut.
            quick, commands = self.cut('offset', True)
        # Whole-file cut for comparison.
        whole, _ = self.cut('offset', False)
        # The quick cut must have seeked.
        self.assertTrue(any('-ss' in command for command in commands), 'the quick cut did not seek')
        # Both cuts must give identical packets.
        self.assertEqual(worker.read_clip_packets(quick), worker.read_clip_packets(whole))

    # Scenario: read a packet table without hashes, then hash only the kept packets with hash_kept. A failure means the windowed
    # hashing reads the file more than once, reads no window, gives different hashes from a full read, or hashes packets it should skip.
    def test_hashing_only_the_kept_stretch_gives_the_whole_file_hashes(self):
        # Repeat for both containers.
        for ext in ('mkv', 'mp4'):
            # Report each container on its own.
            with self.subTest(ext=ext):
                # The 20 second clip for this container.
                source = self.clips[ext]
                # The reference: every packet hashed by reading the whole file.
                full = worker.read_clip_packets(source)
                # The fast table: times and sizes only, no hashes yet.
                table = worker.read_clip_packets(source, hashed=False)
                # No packet may have a hash yet; otherwise 'hashed=False' did nothing.
                self.assertTrue(all(packet['hash'] is None for track in table.values() for packet in track))
                # The packet numbers to keep: track 0 packets 240-359 and track 1 packets 380-559 (tracks are numbered in the order the probe lists them).
                kept = {0: list(range(240, 360)), 1: list(range(380, 560))}
                # Each call to the scanner is recorded here.
                calls = []
                # Keep the real scanner function.
                real = worker.scan_join_packets
                # Wrap the scanner so every call is recorded but still runs for real.
                with patch.object(worker, 'scan_join_packets',
                                  lambda *arguments, **keywords: (calls.append(arguments), real(*arguments, **keywords))[1]):
                    # Fill in the hashes of the kept packets only.
                    worker.hash_kept(source, table, kept)
                # Exactly one scan of the file is allowed.
                self.assertEqual(len(calls), 1, 'it read the file more than once')
                # The fourth argument is the read window; None would mean the whole file was read.
                self.assertIsNotNone(calls[0][3], 'it did not read a window')
                # Check each track's kept packets.
                for index, chosen in kept.items():
                    # Every kept packet number.
                    for i in chosen:
                        # Its hash must equal the hash from the whole-file read.
                        self.assertEqual(table[index][i]['hash'], full[index][i]['hash'])
                # A packet that was not kept must still have no hash (the saving is real).
                self.assertIsNone(table[0][0]['hash'])

    # Scenario: one packet has no usable time (ts is None), so the window cannot be trusted. A failure means hash_kept used a
    # window anyway, or gave wrong hashes after falling back to a whole-file read.
    def test_doubt_about_a_packet_reads_the_whole_file(self):
        # The MKV clip.
        source = self.clips['mkv']
        # Times only, no hashes.
        table = worker.read_clip_packets(source, hashed=False)
        # Damage one packet's time so the worker cannot name a safe window.
        table[0][300]['ts'] = None
        # Record scanner calls.
        calls = []
        # Keep the real scanner.
        real = worker.scan_join_packets
        # Wrap the scanner so the calls are recorded.
        with patch.object(worker, 'scan_join_packets',
                          lambda *arguments, **keywords: (calls.append(arguments), real(*arguments, **keywords))[1]):
            # Ask for hashes of three packets around the damaged one.
            worker.hash_kept(source, table, {0: [299, 300, 301]})
        # A whole-file read passes three arguments; a window read passes more, so all calls must have exactly three.
        self.assertTrue(calls and all(len(call) == 3 for call in calls), 'it read a window although it doubted')
        # Reference hashes from a full read.
        full = worker.read_clip_packets(source)
        # The hashes of the three packets must match the reference.
        self.assertEqual([table[0][i]['hash'] for i in (299, 300, 301)], [full[0][i]['hash'] for i in (299, 300, 301)])

    # Scenario: seek_window is given small packet tables. A failure means it proposes a window when a packet that is shown between
    # the kept ones is not kept, or when a time is missing, which would make a cut that drops or repeats pictures.
    def test_a_cut_that_times_cannot_name_reads_the_whole_file(self):
        # Test helper: build one packet entry as the packet table stores it.
        def stretch(pts, key=False):
            # A packet entry: presentation time, 1/30 s duration, key-picture flag, integer time, and a placeholder hash.
            return {'pts': Fraction(pts), 'duration': Fraction(1, 30), 'key': key, 'ts': round(pts * 1000), 'hash': 'x'}

        # Packet 1 is shown between the kept ones but is not kept (open-group pictures before a keyframe).
        # Three packets: picture 1 is a key picture.
        table = {0: [stretch(0), stretch(1, True), stretch(2)]}
        # Keeping packets 0 and 2 but not 1 leaves a hole, so no window is safe (None).
        self.assertIsNone(worker.seek_window(table, {0: [0, 2]}))
        # Keeping all three is safe, so a window is returned.
        self.assertIsNotNone(worker.seek_window(table, {0: [0, 1, 2]}))
        # Remove packet 1's integer time.
        table[0][1]['ts'] = None
        # With a missing time the window must be refused again.
        self.assertIsNone(worker.seek_window(table, {0: [0, 1, 2]}))

    # Scenario: the first quick cut fails verification (simulated), and the worker must cut again the whole-file way. A failure
    # means the worker gives up, or keeps the bad quick cut, instead of retrying.
    def test_a_bad_quick_cut_is_cut_again_the_whole_file_way(self):
        # The MKV clip.
        source = self.clips['mkv']
        # Keep the real verifier.
        real = worker.verify_staged_packets
        # Counts verification calls.
        seen = []

        # A stand-in verifier: the first call raises, later calls run the real check.
        def once(*arguments, **keywords):
            # Count this call.
            seen.append(1)
            # First call only:
            if len(seen) == 1:
                # Pretend the quick cut changed packets, using the worker's own error wording.
                raise ValueError('Preparing the clip changed the packets in track 1.')
            # Later calls use the real verifier.
            return real(*arguments, **keywords)

        # Install the stand-in verifier for the cut.
        with patch.object(worker, 'verify_staged_packets', once):
            # Cut 8 s to 12 s into the 'again' folder.
            output, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(8), Fraction(12),
                                              self.folder / 'again')
        # Verification ran twice: once for the bad quick cut, once for the repeat.
        self.assertEqual(len(seen), 2)
        # The retry has 120 packets in the video track (4 s at 30 per second), so the whole section is there.
        self.assertEqual(len(worker.read_clip_packets(output)[0]), 120)


# Tests of the MKVToolNix passthrough (#188): when two clips differ only in small marker units (delimiters or filler data),
# the join is done by mkvmerge, which can remove them, and not sent to FFmpeg. They protect picture data staying identical.
class MkvToolNixPassthroughTests(Base):
    # Test helper: make two clips named `name`0 and `name`1 with the given x264 options and test picture.
    # Clips with the colour source get no sound.
    # `sound_seconds` optionally sets the sound length (the picture stays 4 s).
    def made(self, name, extra, picture='testsrc2', sound_seconds=None):
        # One H.264 MKV for each of the two numbers; sound only for the testsrc2 picture.
        return [make_h264(self.folder / f'{name}{n}.mkv', n, 4, extra, picture, sound=picture == 'testsrc2',
                          sound_seconds=sound_seconds)
                for n in range(2)]

    # Scenario: two clips with access unit delimiters (aud) and two with filler data are each joined. A failure means the join went
    # to FFmpeg instead of MKVToolNix, did not say what MKVToolNix removed, or changed any picture.
    def test_delimiters_and_filler_no_longer_send_the_join_to_ffmpeg(self):
        # Two cases: delimiters, and filler data (from a constant-rate HRD stream).
        # The delimiter clips use 3.989333 s of sound (187 * 1024 / 48000): with the 1024 start-up samples that is exactly 188 AAC
        # frames, so the last sound packet has no end padding (#364: MKVToolNix 104 copy mode misplaces end-padded sound; the
        # next test covers that case). The filler clips have no sound.
        for name, extra, picture in (('aud', ('aud=1',), 'testsrc2'),
                                     ('filler', ('nal-hrd=cbr', 'bitrate=2000', 'vbv-maxrate=2000', 'vbv-bufsize=2000'),
                                      'color=c=blue')):
            # Only the delimiter case gets the whole-frame sound length.
            sound_seconds = f'{187 * 1024 / 48000:.6f}' if name == 'aud' else None
            # Report each case separately.
            with self.subTest(name=name):
                # Make the two clips for this case.
                clips = self.made(name, extra, picture, sound_seconds)
                # No clip may end with padded sound, or this test would silently stop testing what it says (#364).
                for clip in clips:
                    # Padding 0 means the last sound packet is a whole frame.
                    self.assertEqual(last_sound_padding(clip), 0, clip)
                # Join them.
                output, text = self.join(clips, f'{name}.mkv')
                # The text must say MKVToolNix did the append.
                self.assertIn('Appending with MKVToolNix', text)
                # A second mkvmerge run, told to copy packets unchanged, is how the worker checks the result.
                self.assertIn('run again told to copy packets unchanged', text)
                # The text must name what was removed.
                self.assertIn('MKVToolNix removed the ' + ('access unit delimiters' if name == 'aud' else 'filler data'),
                              text)
                # The FFmpeg stream-copy path must not have been used.
                self.assertNotIn('FFmpeg stream copy', text)
                # Every picture hash of the joined file must equal the clips' hashes in order.
                self.assertEqual(media.picture_hashes(output),
                                 [h for clip in clips for h in media.picture_hashes(clip)])

    # Scenario (#364): two clips with delimiters and 4 s of sound, which ends part-way through an AAC frame, so newer FFmpeg
    # writes end padding on the last sound packet. MKVToolNix 104's copy-unchanged mode takes that padding off the block
    # length a second time and starts the next section early, so the sound overlaps; the app's overlap check must catch it
    # and the join must go to FFmpeg's stream copy. A failure means a misplaced file was published (the check was weakened),
    # the fallback broke, or the result is not verified and identical in pictures. (The filler case has no sound, so it never
    # met this.) If a fixed MKVToolNix does not misplace, the join must stay on MKVToolNix.
    def test_end_padded_sound_is_never_published_misplaced(self):
        # Two delimiter clips with 4 s of sound (the default length).
        clips = self.made('padded', ('aud=1',))
        # This FFmpeg must write the end padding, or there is nothing to test.
        if last_sound_padding(clips[0]) == 0:
            # Reported as skipped with this reason.
            self.skipTest('this FFmpeg writes no end padding')
        # Ask mkvmerge itself whether copy mode misplaces the second section for these clips.
        misplaced = passthrough_misplaces(clips[0], clips[1], self.folder)
        # Join them the way the app does.
        output, text = self.join(clips, 'padded.mkv')
        # MKVToolNix is tried first and the result must be verified, whichever route finished the job.
        self.assertIn('Appending with MKVToolNix', text)
        # The job must say it joined and verified both clips.
        self.assertIn('Joined and verified 2 clip(s)', text)
        # Every picture hash must equal the clips' hashes in order.
        self.assertEqual(media.picture_hashes(output), [h for clip in clips for h in media.picture_hashes(clip)])
        # No sound packet may be lost or added.
        self.assertEqual(packet_count(output, 'a'), sum(packet_count(clip, 'a') for clip in clips))
        # Misplaced by mkvmerge: the check must have caught it and FFmpeg must have done the join.
        if misplaced:
            # The overlap message names the boundary.
            self.assertIn('Video or audio overlaps at the boundary from', text)
            # The fallback route's name.
            self.assertIn('FFmpeg stream copy', text)
        # Not misplaced (a fixed MKVToolNix): the join must have stayed on MKVToolNix.
        else:
            # The fallback must not have been used.
            self.assertNotIn('FFmpeg stream copy', text)

    # Scenario: clips with nothing to remove are joined. A failure means the extra 'copy packets unchanged' mkvmerge run happens
    # when it is not needed, which is wasted time.
    def test_a_plain_join_does_not_run_mkvtoolnix_twice(self):
        # Two plain clips.
        clips = [make_h264(self.folder / f'plain{n}.mkv', n) for n in range(2)]
        # Join them.
        _, text = self.join(clips, 'plain.mkv')
        # The text must not mention the extra run.
        self.assertNotIn('told to copy packets unchanged', text)


# Tests that the first clip's parameter sets (the SPS/PPS headers that describe the video) are read from the trimmed
# section and not by scanning the clip's whole file, which is the speed saving for long files.
class InventoryFromTheSectionTests(Base):
    # Scenario: join two 6 s clips with the first trimmed to 1-4 s and watch which files video_units reads. A failure means the
    # whole original first clip was read, which is the slow path this work removed.
    def test_the_first_clips_parameter_sets_are_read_from_its_section_not_its_whole_file(self):
        # Two clips.
        clips = [make_h264(self.folder / f'inv{n}.mkv', n, 6) for n in range(2)]
        # Paths that video_units was called on.
        read = []
        # Keep the real function.
        real = worker.video_units

        # A recording wrapper with video_units' signature.
        def watched(path, stream):
            # Record the file it was asked to read.
            read.append(Path(path))
            # Run the real function.
            return real(path, stream)

        # Install the wrapper.
        with patch.object(worker, 'video_units', watched):
            # Join with a 1-4 s trim on the first clip and none on the second.
            output, text = self.join(clips, 'inventory.mkv', trims=[{'start': '1', 'end': '4'}, {}])
        # The join must have produced a file.
        self.assertTrue(output.exists())
        # The untrimmed original first clip must not have been read.
        self.assertNotIn(clips[0], read, read)
        # A staged copy of the first clip (same name, different path) must have been read instead.
        self.assertTrue(any(path.name == 'inv0.mkv' and path != clips[0] for path in read), read)


# Large-file test: skipped when MEEDYA_BIG_TESTS is set to anything other than 1. It makes about 3 GB of files, so it is the
# one test here that can be switched off on small machines.
@unittest.skipUnless(os.environ.get('MEEDYA_BIG_TESTS', '1') == '1', 'switched off')
class LargeFileTests(Base):
    """Two files of about 1.5 GB each, made here and deleted after: two 5 second sections joined."""

    # Runs once; makes two big files.
    @classmethod
    def setUpClass(cls):
        # Base class makes the folder.
        super().setUpClass()
        # Skip when under 10 GB is free.
        if shutil.disk_usage(cls.folder).free < 10 * 10 ** 9:
            # Reason shown in the skip report.
            raise unittest.SkipTest('less than 10 GB is free')
        # The big files.
        cls.big = []
        # Two files.
        for number in range(2):
            # A 10 s 1080p clip with heavy noise (so it is big).
            piece = cls.folder / f'piece{number}.mkv'
            # Make it with FFmpeg: noisy 1080p video, noise sound, low CRF 4 (very high quality, so large), key picture every 25 frames.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      f'testsrc2=s=1920x1080:r=25:d=10,noise=alls=40:allf=t+u,hue=h={number * 90}', '-f', 'lavfi', '-i',
                      f'anoisesrc=r=48000:a=0.3:seed={number + 5}:d=10', '-c:v', 'libx264', '-crf', '4', '-g', '25',
                      '-keyint_min', '25', '-sc_threshold', '0', '-c:a', 'aac', '-ac', '1', '-fflags', '+bitexact', piece)
            # How many copies of the piece are needed to reach about 1.5 GB.
            copies = max(2, int(1.5e9 // piece.stat().st_size) + 1)
            # The big file's name.
            target = cls.folder / f'big{number}.mkv'
            # Append the piece to itself that many times without re-encoding (mkvmerge '+' means append).
            media.run('mkvmerge', '--quiet', '-o', target, piece, *(f'+{piece}' for _ in range(copies - 1)))
            # Delete the small piece.
            piece.unlink()
            # Remember the big file.
            cls.big.append(target)

    # Scenario: join two 5 s sections from two large files, then compare the time to read hashes for a window with the time to
    # hash everything. A failure means the windowed read is not at least twice as fast, so the speed work is lost, or the join fell back to FFmpeg.
    def test_two_sections_from_two_large_files(self):
        # Start the stopwatch.
        started = time.perf_counter()
        # Join one 5 s section (12-17 s) from each big file.
        output, text = self.join(self.big, 'big.mkv', trims=[{'start': '12', 'end': '17'}, {'start': '12', 'end': '17'}])
        # Seconds taken by the quick join.
        quick = time.perf_counter() - started
        # The join must not have used FFmpeg stream copy.
        self.assertNotIn('FFmpeg stream copy', text)
        # Report the time on stderr so it appears in the test log.
        print(f'\nlarge join, two 5 s sections from two {self.big[0].stat().st_size / 1e9:.2f} GB files: {quick:.1f} s',
              file=sys.stderr)
        # What reading each source's whole packet table with hashes alone costs, which is what a join used to do.
        # Restart the stopwatch.
        started = time.perf_counter()
        for clip in self.big:
            # Read each file's table with every packet hashed.
            worker.read_clip_packets(clip)
        # Seconds for the full read.
        whole = time.perf_counter() - started
        # Restart the stopwatch.
        started = time.perf_counter()
        for clip in self.big:
            # Read each table without hashes.
            table = worker.read_clip_packets(clip, hashed=False)
            # Hash only 100 packets (numbers 300-399).
            worker.hash_kept(clip, table, {0: list(range(300, 400))})
        # Seconds for the windowed read.
        windowed = time.perf_counter() - started
        # Report both times.
        print(f'hashed table of both files {whole:.1f} s; times only plus one window {windowed:.1f} s', file=sys.stderr)
        # The windowed read must take under half the time of the full read.
        self.assertLess(windowed, whole / 2)
        # The output must exist.
        self.assertTrue(output.exists())


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    unittest.main()
