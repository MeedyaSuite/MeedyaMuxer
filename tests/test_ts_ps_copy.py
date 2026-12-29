# Check the plain copy of transport streams and program streams (P28, E.1 step 7 first half).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. No real broadcast or disc recording is used."""
# Exact ratios for times in seconds, avoiding float rounding.
from fractions import Fraction
# io.StringIO captures printed text from jobs.
import io
# Path builds file names.
from pathlib import Path
# shutil.which finds ffmpeg and shutil.copy duplicates generated files.
import shutil
# Runs ffmpeg and ffprobe directly to inspect results.
import subprocess
# Used only to extend sys.path.
import sys
# Makes throwaway folders.
import tempfile
# The test framework.
import unittest
# patch helpers that replace stdout, environment and functions for a test.
import unittest.mock

# Make src importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the shared fixtures importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Generators for fake broadcast and disc files (transport streams, program streams, PCM discs).
import broadcast_fixtures as fixtures
# Low-level MP4 box reader used to inspect picture-shape tables.
import library_metadata as library
# The plain-copy planner and damage reporter under test.
import plain_copy
# Finds the cut points inside a transport stream that holds several recordings.
import ts_segments
# The remux worker, including copy_plain.
import remux_helper as worker
from swift_source import app_source

# Truthy only when both tools are on PATH; the generated-file classes are skipped otherwise.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


# Protects: the pure-text rules of the plain copy of transport streams: which FFmpeg messages
# mean 'damaged packet, carry on' and which mean 'stop', how damage is worded, and when a
# broken time sequence can be proved repairable. No media is needed. A failure means damaged
# recordings are wrongly refused, or a real error is wrongly ignored.
class MessageTests(unittest.TestCase):
    # Scenario: four FFmpeg log lines. The two about a corrupt packet are damage (stream 0 at
    # 126000 ticks of the 90 kHz clock, which is 1.4 s); the codec warning is ignored; the muxing
    # error must stop the job.
    def test_damage_messages_are_read_and_others_stop(self):
        # A fake log: first line, a corrupt packet with a decode time stamp...
        text = ('[in#0/mpegts @ 0x1] [warning] Packet corrupt (stream = 0, dts = 126000).\n'
                # ...the same damage reported in another form...
                '[in#0/mpegts @ 0x1] [warning] corrupt input packet in stream 0\n'
                # ...a harmless warning...
                '[mov @ 0x2] [warning] track 1: codec frame size is not set\n'
                # ...and a real error.
                '[out#0/mp4 @ 0x3] [error] Error muxing a packet\n')
        # Split the log into damage entries and stopping errors.
        damaged, stopping = plain_copy.read_messages(text)
        # One damaged spot, deduplicated: stream 0 at 7/5 s (126000 / 90000).
        self.assertEqual(damaged, [(0, Fraction(7, 5))])
        # Exactly one line that must stop the job...
        self.assertEqual(len(stopping), 1)
        # ...and it is the muxing error.
        self.assertIn('Error muxing', stopping[0])

    # Scenario: three damaged spots (two on stream 0, one on stream 1 at the same time as the
    # first) are worded as a list of distinct times. A failure means the user is told the wrong
    # times, or told something was repaired.
    def test_damage_is_named_in_seconds(self):
        # Build the sentence from (stream, time) pairs.
        sentence = plain_copy.say_damage([(0, Fraction(7, 5)), (1, Fraction(7, 5)), (0, Fraction(9, 5))])
        # Times are listed once each, in order, to two decimals.
        self.assertIn('1.40 s, 1.80 s', sentence)
        # The sentence states plainly that the damage was left as it is.
        self.assertIn('nothing was removed or repaired', sentence)
        # No damage gives no sentence.
        self.assertEqual(plain_copy.say_damage([]), '')

    # Scenario: six frames 2880 ticks apart; one has a repeated time stamp. The repair must
    # fix only that one frame and return the evenly spaced times. A failure means regular files
    # get changed or the repair picks the wrong frame.
    def test_timing_repair_prediction(self):
        # Six (time, duration) pairs on a perfect grid, 2880 ticks apart.
        steady = [(45000 + number * 2880, 2880) for number in range(6)]
        # A perfect grid needs no repair (None).
        self.assertIsNone(plain_copy.timing_repair(steady))
        # Break it: frame 3 repeats frame 4's time, so two frames share one time.
        slipped = steady[:3] + [(steady[4][0], 2880)] + steady[4:]
        # Ask for the repaired times and the list of changed positions.
        new, changed = plain_copy.timing_repair(slipped)
        # Only position 3 was changed.
        self.assertEqual(changed, [3])
        # The repaired list equals the original perfect grid.
        self.assertEqual(new, [time for time, _ in steady[:5]] + [steady[5][0]])

    # Scenario: three situations where the right time cannot be proved. Each must raise
    # ValueError instead of guessing.
    def test_timing_repair_refuses_what_it_cannot_prove(self):
        # Case 1: the first two frames share a time, so there is no earlier frame to measure from.
        # The first frame shares a time: nothing is known before it.
        # Expect ValueError.
        with self.assertRaises(ValueError):
            # Frames 0 and 1 both at time 100.
            plain_copy.timing_repair([(100, 2880), (100, 2880), (2980, 2880)])
        # Case 2: the repaired time would not land on the frame grid between its neighbours.
        # The repaired time would not sit on the grid between the neighbours.
        # Expect ValueError.
        with self.assertRaises(ValueError):
            # A repeated time 1000 ticks after the previous one; not a whole frame step, so unprovable.
            plain_copy.timing_repair([(0, 2880), (2880, 2880), (2880 + 1000, 2880), (2880 + 1000, 2880)])
        # Case 3: missing times.
        with self.assertRaises(ValueError):
            # Entries with no duration or time at all.
            plain_copy.timing_repair([(0, None), (None, None)])


# Protects: the plain copy of real transport stream and program stream files (broadcast .ts,
# DVD .vob/.mpg, HD DVD .evo) to MKV, MP4 and MOV: damaged packets are skipped and named,
# and program stream sound is put back on an even frame grid without changing the audio
# data. A failure means damaged recordings are refused again or sound timing is uneven.
# Skipped without FFmpeg and ffprobe.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class GeneratedCopyTests(unittest.TestCase):
    @classmethod
    # Generates the shared source files once.
    def setUpClass(cls):
        # A temporary folder object, kept on the class so tearDownClass can delete it.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # A clean transport stream.
        fixtures.make_transport(cls.folder / 'a43.ts')
        # A copy of it with damaged packets.
        fixtures.make_damaged(cls.folder / 'a43.ts', cls.folder / 'damaged.ts')
        # A program stream whose sound has a late time stamp at 30000 ticks, the fault the repair exists for.
        fixtures.make_program(cls.folder / 'prog.vob', late=(30000,))
        # The same bytes under the .mpg name...
        shutil.copy(cls.folder / 'prog.vob', cls.folder / 'prog.mpg')
        # ...and under the .evo name, to prove the extension does not matter.
        shutil.copy(cls.folder / 'prog.vob', cls.folder / 'clip.evo')
        # A program stream with correct times, which must be left alone.
        fixtures.make_program(cls.folder / 'clean.vob')

    @classmethod
    # Deletes the temporary folder after the last test.
    def tearDownClass(cls):
        # Remove the folder and its files.
        cls.holder.cleanup()

    # Helper: runs the worker's plain copy of a generated file into a new numbered folder.
    # Returns (output path, list of progress lines, final message). Fails if no output exists.
    def copy(self, name, extension):
        # A fresh unique folder (so repeated copies never clash) plus the source's name with the new extension.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        # Collects the progress lines.
        lines = []
        # Run the plain copy; lines.append receives each progress line.
        message = worker.copy_plain(self.folder / name, out, lines.append)
        # The output file must exist.
        self.assertTrue(out.exists())
        # Hand back everything the tests inspect.
        return out, lines, message

    # Helper: the set of distinct gaps (seconds, 4 decimals) between consecutive packets of one stream.
    # An even grid gives a single value.
    def sound_steps(self, path, stream):
        # Ask ffprobe for just the packet times of the chosen stream, one per line (csv without header).
        text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(stream), '-show_entries',
                               'packet=pts_time', '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout
        # Parse each time as an exact fraction.
        times = [Fraction(line) for line in text.split()]
        # Differences of neighbouring pairs, rounded, collected in a set (duplicates collapse).
        return {round(float(b - a), 4) for a, b in zip(times, times[1:])}

    # Scenario: confirm the damaged file really breaks a plain FFmpeg copy when -xerror (stop on
    # first error) is set. This is the proof the fixture reproduces the original fault; if it
    # fails, the later tests prove nothing.
    def test_the_damaged_file_failed_with_stop_on_error(self):
        # Why: this is the behaviour before the fix.
        # The parent behaviour, kept as the proof that the fixture reproduces the fault.
        # Copy every stream to the null muxer (no file written), stopping at the first error.
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-i', str(self.folder / 'damaged.ts'),
                                 '-map', '0', '-c', 'copy', '-f', 'null', '-'], capture_output=True, text=True)
        # FFmpeg must fail...
        self.assertNotEqual(result.returncode, 0)
        # ...for the expected reason.
        self.assertIn('corrupt input packet', result.stderr)

    # Scenario: the damaged recording is copied to MKV, MP4 and MOV. The log must name the
    # damage times, the message must say 3 tracks were saved and verified, and the output must
    # hold as many packets as the source. A failure means damaged files are refused or lose packets.
    def test_damaged_recording_is_copied_to_every_output_and_the_times_are_named(self):
        # Hash every packet of the source for a later count.
        source = worker.packet_hashes(self.folder / 'damaged.ts')
        # Each output type.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each type separately.
            with self.subTest(extension=extension):
                # Run the copy.
                out, lines, message = self.copy('damaged.ts', extension)
                # A progress line names the two damaged times; the lines are the failure message.
                self.assertTrue(any('damaged at 1.40 s, 1.80 s' in line for line in lines), lines)
                # The final message confirms three tracks.
                self.assertIn('Saved and verified 3 track', message)
                # No packet was dropped.
                self.assertEqual(len(worker.packet_hashes(out)), len(source))

    # Scenario: a clean file must produce no 'damaged' line. A failure means false alarms.
    def test_a_clean_transport_stream_reports_no_damage(self):
        # Copy the clean file to MP4.
        _, lines, _ = self.copy('a43.ts', '.mp4')
        # No progress line mentions damage.
        self.assertFalse([line for line in lines if 'damaged' in line])

    # Scenario: ask for an output in a folder that does not exist. This is a real error, not
    # damage, so copy_damaged must raise RuntimeError instead of carrying on.
    def test_another_error_still_stops_a_transport_copy(self):
        # An ffmpeg command copying every stream into an MP4...
        command = [worker.tool('ffmpeg'), '-v', 'level+warning', '-nostdin', '-i', str(self.folder / 'a43.ts'),
                   # ...whose destination folder does not exist, so ffmpeg fails to open it.
                   '-map', '0', '-c', 'copy', '-f', 'mp4', '-n', str(self.folder / 'no-such-folder' / 'x.mp4')]
        # The failure must surface as RuntimeError.
        with self.assertRaises(RuntimeError):
            # Run the damage-tolerant copier with a do-nothing progress callback.
            worker.copy_damaged(command, lambda line: None)

    # Scenario: copy the faulty program stream to MP4 with plain FFmpeg and +genpts (generate
    # missing time stamps). It must fail with 'Non-monotonic DTS', proving the fixture shows
    # the fault that the repair fixes.
    def test_program_stream_fault_is_reproduced_without_the_repair(self):
        # Plain FFmpeg copy to MP4 (-y overwrites) with no repair step.
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-fflags', '+genpts', '-i',
                                 str(self.folder / 'prog.vob'), '-map', '0', '-c', 'copy', '-f', 'mp4',
                                 str(self.folder / 'plain.mp4'), '-y'], capture_output=True, text=True)
        # FFmpeg must fail...
        self.assertNotEqual(result.returncode, 0)
        # ...because decode times go backwards.
        self.assertIn('Non-monotonic DTS', result.stderr)

    # Scenario: three differently named copies of the faulty program stream go to three
    # containers; the log must say the times were corrected to the frame grid, and the sound
    # packet times of streams 1 and 2 must then be evenly spaced (32 ms, the AC-3 frame length).
    def test_program_streams_copy_to_every_output_with_even_sound_times(self):
        # Each source name.
        for name in ('prog.mpg', 'prog.vob', 'clip.evo'):
            # Each output type.
            for extension in ('.mp4', '.mov', '.mkv'):
                # Report each combination separately.
                with self.subTest(name=name, extension=extension):
                    # Run the copy.
                    out, lines, _ = self.copy(name, extension)
                    # The log reports the repair.
                    self.assertTrue(any('corrected to the frame grid' in line for line in lines), lines)
                    # The two sound streams.
                    for stream in (1, 2):
                        # Gaps between consecutive sound packets.
                        steps = self.sound_steps(out, stream)
                        # Why the MKV tolerance: it stores times in whole milliseconds, so 32 ms frames can show as 31 or 33.
                        # MKV keeps millisecond times, so a frame of 32 ms may be 31 or 33.
                        # Allowed gap values for this container.
                        limit = {0.032, 0.031, 0.033} if extension == '.mkv' else {0.032}
                        # Set comparison: every observed gap must be one of the allowed values.
                        self.assertLessEqual(steps, limit, steps)

    # Scenario: a clean program stream is copied with no 'frame grid' message, and the faulty
    # one must keep identical track data (digests) after the repair. A failure means the repair
    # touches clean files or alters the audio and video bytes, not just the times.
    def test_repair_changes_only_times_and_leaves_clean_files_alone(self):
        # Copy the clean file.
        out, lines, _ = self.copy('clean.vob', '.mp4')
        # No repair was announced for it.
        self.assertFalse([line for line in lines if 'frame grid' in line])
        # Digest of every media track of the faulty source.
        source = worker.track_digests(self.folder / 'prog.vob', plain_copy.media_tracks(worker.probe(self.folder / 'prog.vob')))
        # Copy the faulty file.
        out, _, _ = self.copy('prog.vob', '.mp4')
        # Digest of every media track of the output.
        written = worker.track_digests(out, plain_copy.media_tracks(worker.probe(out)))
        # Digests must match in order: the data is the same, only the timing changed.
        self.assertEqual(list(source.values()), list(written.values()))


# Protects (P29): PCM sound from Blu-ray (.m2ts) and DVD (.vob) is reformatted so MP4,
# MOV and MKV accept it, and the decoded samples stay identical, other sound is copied
# byte for byte, a change in the samples is detected, and WebM still refuses disc PCM.
# A failure means disc sound could be altered silently. Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class DiscSoundTests(unittest.TestCase):
    """P29: Blu-ray and DVD PCM is reformatted, and the decoded samples are compared."""

    @classmethod
    # Generates three disc-style sources once.
    def setUpClass(cls):
        # Temporary folder object.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # Blu-ray style file with 24-bit PCM plus AC-3 sound.
        fixtures.make_disc(cls.folder / 'disc.m2ts')
        # The same with 16-bit PCM.
        fixtures.make_disc(cls.folder / 'disc16.m2ts', bits=16)
        # A DVD program stream with its 16-bit big-endian PCM sound.
        fixtures.make_dvd_pcm(cls.folder / 'dvd.vob')

    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove the folder.
        cls.holder.cleanup()

    # Helper: SHA-256 hash of one stream's decoded audio samples (as 32-bit PCM), so different
    # containers can be compared by what they sound like. Returns the hash text.
    def samples(self, path, stream):
        # Decode the chosen stream to 32-bit little-endian PCM and write only its hash (-f hash) to standard output.
        return subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream}', '-c:a',
                               'pcm_s32le', '-f', 'hash', '-hash', 'sha256', '-'], capture_output=True,
                              text=True).stdout.strip()

    # Helper: plain copy into a new folder. Optional lines list receives progress lines.
    # Returns (output path, final message).
    def copy(self, name, extension, lines=None):
        # Unique folder and output name.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        # Run the copy; when no list was given a throwaway one swallows the lines.
        message = worker.copy_plain(self.folder / name, out, (lines if lines is not None else []).append)
        # Hand back path and message.
        return out, message

    # Scenario: each of three disc files goes to MKV, MP4 and MOV. The log must say 'plain <codec>',
    # the first audio stream must have the expected PCM codec, and its decoded samples must
    # equal the source's. A failure means disc sound was changed in the copy.
    def test_every_output_holds_the_same_decoded_samples(self):
        # Each source and the PCM codec its output should have.
        for name, codec in (('disc.m2ts', 'pcm_s24le'), ('disc16.m2ts', 'pcm_s16le'), ('dvd.vob', 'pcm_s16le')):
            # Each container.
            for extension in ('.mkv', '.mp4', '.mov'):
                # Report each combination.
                with self.subTest(name=name, extension=extension):
                    # Collects progress lines.
                    lines = []
                    # Run the copy.
                    out, message = self.copy(name, extension, lines)
                    # The job reports success after its own checking.
                    self.assertIn('Saved and verified', message)
                    # A log line says this codec was copied as plain PCM.
                    self.assertTrue(any('plain ' + codec in line for line in lines), lines)
                    # Probe the output.
                    written = worker.probe(out)
                    # Keep just the audio streams.
                    audio = [stream for stream in written['streams'] if stream['codec_type'] == 'audio']
                    # The first audio stream has the expected codec.
                    self.assertEqual(audio[0]['codec_name'], codec)
                    # An independent check of the sound, separate from the app's own verification.
                    # The sound is also compared here, apart from the app's own check.
                    # Decoded hash of source stream 1 equals the hash of the output's first audio stream.
                    self.assertEqual(self.samples(self.folder / name, 1), self.samples(out, audio[0]['index']))

    # Scenario: the disc file also holds AC-3 sound. It must be copied untouched while only
    # the PCM is reformatted. A failure means non-PCM tracks are re-encoded or reordered.
    def test_the_other_sound_of_a_disc_file_is_still_copied_byte_for_byte(self):
        # Copy to MP4.
        out, _ = self.copy('disc.m2ts', '.mp4')
        # Audio streams of the result.
        tracks = [stream for stream in worker.probe(out)['streams'] if stream['codec_type'] == 'audio']
        # PCM first, AC-3 second, as in the source.
        self.assertEqual([stream['codec_name'] for stream in tracks], ['pcm_s24le', 'ac3'])
        # The source's AC-3 stream (index 2).
        source = worker.probe(self.folder / 'disc.m2ts')['streams'][2]
        # Digest of the raw AC-3 data is the same before and after.
        self.assertEqual(worker.track_digest(self.folder / 'disc.m2ts', source), worker.track_digest(out, tracks[1]))

    # Scenario: replace the digest function so the output's samples appear different from
    # the source's. The copy must fail with a message about decoded samples. This proves the
    # verification can fail, which a passing run cannot show.
    def test_changed_samples_are_caught(self):
        # Keep the real function.
        original = worker.decoded_digest

        # Stand-in digest: honest for the source (.m2ts) but 'changed' + digest for any other file.
        def tampered(path, stream):
            # The true digest.
            digest = original(path, stream)
            # Falsify results for output files only.
            return digest if str(path).endswith('.m2ts') else 'changed' + digest

        # Use the falsified function while copying.
        with unittest.mock.patch.object(worker, 'decoded_digest', tampered):
            # The copy must fail.
            with self.assertRaises(RuntimeError) as caught:
                # Attempt the copy.
                self.copy('disc.m2ts', '.mp4')
        # The error is about decoded samples, not some other fault.
        self.assertIn('decoded samples', str(caught.exception))

    # Scenario: WebM cannot hold PCM, so planning a disc file into .webm must raise instead of
    # converting it silently.
    def test_webm_still_refuses_disc_pcm(self):
        # Expect RuntimeError.
        with self.assertRaises(RuntimeError):
            # Plan a WebM copy of the disc file.
            plain_copy.plan(worker.probe(self.folder / 'disc.m2ts'), '.webm')

    # Scenario: Apple's own decoder (through a small Swift program) must read the reformatted PCM
    # in MP4 and MOV. Skipped without swiftc. A failure means files that FFmpeg accepts do not
    # play on Apple software.
    def test_apple_decodes_the_reformatted_sound_in_mp4_and_mov(self):
        # Helper that decodes audio with Apple's own frameworks; imported here so the other tests run without it.
        import apple_check
        # No Swift compiler available...
        if not apple_check.SWIFTC:
            # ...so skip this test.
            self.skipTest('swiftc is not installed')
        # The two Apple container types.
        for extension in ('.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Copy the disc file.
                out, _ = self.copy('disc.m2ts', extension)
                # Decode the first track at 48 kHz with Apple's reader; the result is the samples.
                _, sound = apple_check.decode(out, rate=48000, track=0)
                # Expected length: 4 seconds at 48000 samples a second, less 10 percent allowed for trimming.
                # Four seconds at 48000, plus what Apple's reader pads.
                # At least 90 percent of the expected samples came out.
                self.assertGreater(len(sound), 4 * 48000 * 0.9)


# Protects (P29): a transport stream with PGS (picture) subtitles goes through the full
# workflow, not the plain copy: MKV keeps the track, MP4 and MOV get '.sup' sidecar files,
# disc sound with PGS is saved in every format, and a plain stream still uses the plain
# copy. A failure means picture subtitles are lost or the wrong path is taken.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class PictureSubtitleTests(unittest.TestCase):
    """P29: a transport stream with PGS pictures goes through the full workflow."""

    @classmethod
    # Generates the shared sources once.
    def setUpClass(cls):
        # Temporary folder object.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # A transport stream with video, AC-3 sound and a PGS subtitle track.
        fixtures.make_pgs_transport(cls.folder / 'pgs.m2ts')
        # A transport stream with no picture subtitles.
        fixtures.make_transport(cls.folder / 'plain.ts')

    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove the folder.
        cls.holder.cleanup()

    # Helper: runs the full native job (as the app would) on a generated file.
    # Extra keyword options are merged into the job. Returns (output path, printed text).
    # Side effects: output and run log are written in temporary folders only.
    def run_job(self, name, extension, **options):
        # Fresh output folder and name.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        # A job dictionary: source and destination paths, subtitles kept, no AAC conversion...
        job = {'source': str(self.folder / name), 'destination': str(out), 'subtitles': True, 'aac': False,
               # ...no audio changes, no titles, plus any caller options (** merges them in).
               'audio_changes': False, 'titles': [], **options}
        # The next with-statement spans three lines: it captures printed text, points HOME at a
        # throw-away folder so the run log lands there, and pretends the dependency check passes.
        # The run log goes to a temporary home, not the real one.
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) as printed, \
                unittest.mock.patch.dict('os.environ', {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                unittest.mock.patch.object(worker, 'check_dependencies', return_value=True):
            # Run the job in batch mode (no dialogs).
            worker.run_native_job(job, batch=True)
        # Return the output path and everything the job printed.
        return out, printed.getvalue()

    # Scenario: the queue inspection says plain-copy formats are available for the plain file
    # but not for the PGS one. A failure means the app offers the wrong options for a file.
    def test_inspection_offers_the_full_options_only_for_a_transport_stream_with_pgs(self):
        # Inspect the PGS file.
        pgs = worker.queue_inspection(worker.probe(self.folder / 'pgs.m2ts'), self.folder / 'pgs.m2ts')
        # Inspect the plain file.
        plain = worker.queue_inspection(worker.probe(self.folder / 'plain.ts'), self.folder / 'plain.ts')
        # The PGS file must not offer plain formats.
        self.assertFalse(pgs.get('plainFormats'))
        # The plain file must offer them.
        self.assertTrue(plain.get('plainFormats'))

    # Scenario: PGS file to MKV. The subtitle track stays inside, the log says it went through
    # the full workflow, the source bytes are unchanged and no extra file is left beside the output.
    def test_mkv_keeps_the_pgs_track_and_the_source_is_untouched(self):
        # Keep the source's bytes to compare later.
        before = (self.folder / 'pgs.m2ts').read_bytes()
        # Run the job.
        out, printed = self.run_job('pgs.m2ts', '.mkv')
        # Codec names of the output streams.
        codecs = [stream['codec_name'] for stream in worker.probe(out)['streams']]
        # Video, sound and the PGS subtitle are all there.
        self.assertEqual(codecs, ['h264', 'ac3', 'hdmv_pgs_subtitle'])
        # The job said which path it took.
        self.assertIn('goes through the full workflow', printed)
        # The source file is byte-identical.
        self.assertEqual((self.folder / 'pgs.m2ts').read_bytes(), before)
        # The output folder holds only the output (no temporary or sidecar leftovers); the listing is the failure message.
        self.assertFalse([path for path in out.parent.iterdir() if path != out], list(out.parent.iterdir()))

    # Scenario: MP4 and MOV cannot hold PGS, so the subtitles are saved as .sup files beside
    # the output ('<name>.<language>.sup', D-554), and not embedded. A failure means the subtitles
    # vanish for these containers.
    def test_mp4_and_mov_get_the_picture_subtitles_as_sidecars(self):
        # Both container types.
        for extension in ('.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Run the job.
                out, _ = self.run_job('pgs.m2ts', extension)
                # Codec names in the output.
                codecs = [stream['codec_name'] for stream in worker.probe(out)['streams']]
                # No PGS stream inside the file.
                self.assertNotIn('hdmv_pgs_subtitle', codecs)
                # No sidecar folder any more (D-554): the original is saved beside the output as '<name>.<language>.sup'.
                self.assertFalse(out.with_name(out.name + '.subtitles').exists(), list(out.parent.iterdir()))
                # It holds at least one .sup (PGS subtitle) file, named like the output without its ending.
                found = list(out.parent.glob(out.stem + '.*.sup'))
                self.assertTrue(found, list(out.parent.iterdir()))
                # No track number in the name and no draft or review file.
                self.assertFalse([path for path in out.parent.iterdir() if 'ocr' in path.name or path.name == 'manifest.json'])

    # Scenario (#181 point 4): 5.1 PCM sound plus PGS subtitles, once refused everywhere, must
    # now save in MKV, MP4 and MOV with the PCM kept. A failure means that combination is refused again.
    def test_disc_sound_with_picture_subtitles_is_saved_in_every_format(self):
        # The fault this guards against.
        # #181 point 4: a Blu-ray style file with 5.1 (side) PCM and PGS used to be refused in every format.
        # Make a 3-second Blu-ray style file with 5.1 (side) channel layout PCM.
        fixtures.make_disc_layout(self.folder / 'disc51.m2ts', '5.1(side)', seconds=3)
        # Combine the two files with FFmpeg: all of the 5.1 file plus stream 2 of the PGS file...
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-i', str(self.folder / 'disc51.m2ts'), '-i',
                        str(self.folder / 'pgs.m2ts'), '-map', '0', '-map', '1:2', '-c', 'copy', '-f', 'mpegts',
                        '-mpegts_m2ts_mode', '1', '-streamid', '0:4113', '-streamid', '1:4352', '-streamid', '2:4608',
                        # Write both.m2ts (-mpegts_m2ts_mode gives 192-byte packets; -streamid sets fixed packet IDs); check=True raises if FFmpeg fails.
                        str(self.folder / 'both.m2ts')], check=True)
        # Each container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Run the job.
                out, printed = self.run_job('both.m2ts', extension)
                # Codec names.
                codecs = [stream['codec_name'] for stream in worker.probe(out)['streams']]
                # Video then the 24-bit sound, in that order: stored as FLAC in MKV and ALAC in MP4 and MOV (D-603), never as large PCM.
                self.assertEqual(codecs[:2], ['h264', 'flac' if extension == '.mkv' else 'alac'])
                # The log mentions the output name differing (the subtitle sidecars or renamed output explain it).
                self.assertIn('the name differs', printed)

    # Scenario: a stream with no picture subtitles must still use the plain copy path.
    def test_a_plain_transport_stream_still_takes_the_plain_copy(self):
        # Run the job.
        out, printed = self.run_job('plain.ts', '.mp4')
        # The job said it used the plain copy.
        self.assertIn('This is a plain copy', printed)
        # The output exists.
        self.assertTrue(out.exists())


# Helper: each stream's packet data hashes in order, as ffprobe reads them.
# Returns {stream index: [sha256 hex, ...]}. Runs ffprobe.
def packet_lists(path):
    """Each stream's packet hashes, in order, as ffprobe reads them."""
    # List every packet's stream number and a SHA-256 hash of its data, in compact one-line form.
    text = subprocess.run(['ffprobe', '-v', 'error', '-show_packets', '-show_entries', 'packet=stream_index,data_hash',
                           '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path)],
                          capture_output=True, text=True).stdout
    # Result dictionary.
    found = {}
    # One packet per line.
    for line in text.splitlines():
        # Turn 'key=value|key=value' into a dictionary, skipping pieces without '='.
        fields = dict(piece.split('=', 1) for piece in line.split('|') if '=' in piece)
        # Append this hash to its stream's list, creating the list the first time.
        found.setdefault(int(fields['stream_index']), []).append(fields['data_hash'])
    # Return all lists.
    return found


# Helper: duration of a file in seconds from its probe data.
def seconds(path):
    # ffprobe stores the duration as text; convert to a float.
    return float(worker.probe(path)['format']['duration'])


# Protects (P30): a transport stream that holds several back-to-back recordings is cut at
# the exact packet where one ends, each part is copied, and the parts are joined without
# losing or repeating a packet, or refused with a plain reason when the tracks differ.
# A failure means broadcast recordings with joins are mishandled. Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SpliceTests(unittest.TestCase):
    """P30: a transport stream that holds several recordings is cut, each part copied, and the parts joined."""

    @classmethod
    # Generates several recordings and joined files once.
    def setUpClass(cls):
        # Temporary folder object.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # Short name for the recording generator.
        make = fixtures.make_recording
        # Recording A (MPEG-2 video, default tone).
        make(cls.folder / 'a.ts')
        # Recording B with a different sound tone (330 Hz) so the two can be told apart.
        make(cls.folder / 'b.ts', frequency=330)
        # Concatenate A and B bytes into splice.ts: the recordings' time stamps start again at the join.
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'b.ts', cls.folder / 'splice.ts')
        # Recording with different packet IDs, so the programme table (PMT) changes at the join.
        make(cls.folder / 'pa.ts', start_pid=512)
        # A followed by it: a programme table change is the cut sign here.
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'pa.ts', cls.folder / 'pmtsame.ts')
        # A recording with a 16:9 picture shape.
        make(cls.folder / 'wide.ts', aspect='16:9')
        # A then wide: the picture shape changes at the join.
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'wide.ts', cls.folder / 'shape.ts')
        # A recording with one sound track instead of two.
        make(cls.folder / 'fewer.ts', sounds=1, start_pid=512)
        # A then fewer: the track list changes, which a join cannot hold.
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'fewer.ts', cls.folder / 'pmtchange.ts')
        # H.264 recording.
        make(cls.folder / 'h1.ts', codec='h264')
        # Second H.264 recording with another tone.
        make(cls.folder / 'h2.ts', codec='h264', frequency=330)
        # Wide H.264 recording.
        make(cls.folder / 'hwide.ts', codec='h264', aspect='16:9', frequency=330)
        # H.264 shape change join.
        fixtures.join_files(cls.folder / 'h1.ts', cls.folder / 'hwide.ts', cls.folder / 'hshape.ts')
        # H.264 plain splice (not used by any test in this file).
        fixtures.join_files(cls.folder / 'h1.ts', cls.folder / 'h2.ts', cls.folder / 'hsplice.ts')
        # A damaged copy of A, to check damage is not mistaken for a cut.
        fixtures.make_damaged(cls.folder / 'a.ts', cls.folder / 'damaged.ts')

    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove the folder.
        cls.holder.cleanup()

    # Helper: the list of (packet number, reason) cuts found in a file, or None if it is not a
    # transport stream.
    def cuts(self, name):
        # Search the file for cuts.
        found = ts_segments.find_cuts(self.folder / name)
        # The third item is the cut list; None when nothing was recognised.
        return found[2] if found else None

    # Scenario: splice.ts is A then B. The only cut must fall at A's size divided by 188 (the
    # packet size), and the two written parts must equal A and B byte for byte. A failure means a
    # cut is a packet out, or the parts differ from the original recordings.
    def test_the_cut_is_at_the_exact_packet_and_the_parts_equal_the_recordings(self):
        # Find the cuts.
        found = ts_segments.find_cuts(self.folder / 'splice.ts')
        # One cut, at the packet where A ends (integer division by 188 bytes per packet).
        self.assertEqual([cut for cut, _ in found[2]], [(self.folder / 'a.ts').stat().st_size // 188])
        # Write each part to a file.
        parts = ts_segments.write_parts(self.folder / 'splice.ts', self.folder, found)
        # Part 1 is exactly A.
        self.assertEqual(parts[0].read_bytes(), (self.folder / 'a.ts').read_bytes())
        # Part 2 is exactly B.
        self.assertEqual(parts[1].read_bytes(), (self.folder / 'b.ts').read_bytes())
        # Tidy up the part files.
        for part in parts:
            # Delete this part file.
            part.unlink()

    # Scenario: the same stream in M2TS form (each 188-byte packet preceded by a 4-byte time
    # stamp, 192 bytes in all) must give a packet size of 192 and the same cut position. A failure
    # means Blu-ray style files are cut at the wrong place.
    def test_m2ts_packets_are_cut_with_their_four_byte_prefix(self):
        # The plain transport stream bytes.
        data = (self.folder / 'splice.ts').read_bytes()
        # Put a 4-byte dummy prefix before every 188-byte packet.
        prefixed = b''.join(b'\0\0\0\1' + data[at:at + 188] for at in range(0, len(data), 188))
        # Where to save it.
        path = self.folder / 'splice.m2ts'
        # Write the converted stream.
        path.write_bytes(prefixed)
        # Find cuts in it.
        found = ts_segments.find_cuts(path)
        # The detected packet size is 192.
        self.assertEqual(found[0], 192)
        # The cut is at the same packet number as before.
        self.assertEqual([cut for cut, _ in found[2]], [(self.folder / 'a.ts').stat().st_size // 188])

    # Scenario: damage is not a cut; a clean recording has none; a non-transport file gives None.
    # A failure means false cuts split a good recording.
    def test_damage_a_clean_file_and_other_formats_are_not_cut(self):
        # The damaged file has no cuts.
        self.assertEqual(self.cuts('damaged.ts'), [])
        # The clean file has no cuts.
        self.assertEqual(self.cuts('a.ts'), [])
        # Write 2200 bytes of text that is not a transport stream.
        (self.folder / 'text.bin').write_bytes(b'not a transport stream' * 100)
        # It is not recognised at all (None).
        self.assertIsNone(ts_segments.find_cuts(self.folder / 'text.bin'))

    # Scenario: each splice must give the right reason for the cut: a changed programme table
    # (pmtsame.ts) or restarted time stamps (splice.ts).
    def test_a_programme_table_change_is_a_cut(self):
        # Reason for the PMT join.
        self.assertEqual([reason for _, reason in self.cuts('pmtsame.ts')], ['its programme table changes'])
        # Reason for the plain splice.
        self.assertEqual([reason for _, reason in self.cuts('splice.ts')], ['its timestamps start again'])

    # Helper: runs the plain copy of a spliced file with HOME, stdout and stderr redirected.
    # Returns (output path, final message). The run log goes to the throwaway home.
    def join(self, name, extension):
        # Fresh output folder and name.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        # A throwaway home folder for the run log.
        home = tempfile.mkdtemp(dir=self.folder)
        # Point HOME at the throwaway folder and hide printed output (one with-statement over three lines).
        with unittest.mock.patch.dict('os.environ', {'HOME': home}), \
                unittest.mock.patch('sys.stdout', new_callable=io.StringIO), \
                unittest.mock.patch('sys.stderr', new_callable=io.StringIO):
            # Run the plain copy, ignoring progress lines.
            message = worker.copy_plain(self.folder / name, out, lambda line: None)
        # Return path and message.
        return out, message

    # Scenario: two splices to three containers. Every packet of both recordings must appear
    # once, in order, and the durations must add up to within 0.15 s. A failure means a join
    # loses, repeats or reorders packets.
    def test_recordings_are_joined_with_every_packet_once_and_the_durations_add_up(self):
        # Each spliced file with the names of its two recordings.
        for name, first, second in (('splice.ts', 'a.ts', 'b.ts'), ('pmtsame.ts', 'a.ts', 'pa.ts')):
            # Each container.
            for extension in ('.mkv', '.mp4', '.mov'):
                # Report each combination.
                with self.subTest(name=name, extension=extension):
                    # Run the join.
                    out, message = self.join(name, extension)
                    # The message says two recordings were joined.
                    self.assertIn('2 joined recordings', message)
                    # Packet hashes of recording one and of the output.
                    wanted, got = packet_lists(self.folder / first), packet_lists(out)
                    # Packet hashes of recording two.
                    other = packet_lists(self.folder / second)
                    # Check each stream.
                    for stream in wanted:
                        # First recording's packets followed by the second's equal the output's, packet for packet.
                        self.assertEqual(wanted[stream] + other[stream], got[stream], f'stream {stream}')
                    # Output duration equals the sum of the two durations...
                    self.assertAlmostEqual(seconds(out), seconds(self.folder / first) + seconds(self.folder / second),
                                           # ...within 0.15 seconds.
                                           delta=0.15)
                    # No leftover files beside the output.
                    self.assertFalse([path for path in out.parent.iterdir() if path != out])

    # Scenario: a splice whose track list changes (two sounds to one) must stop with a message
    # about tracks differing and nothing saved, and must leave no splice working folder behind.
    def test_a_change_of_tracks_the_join_cannot_hold_stops_before_anything_is_saved(self):
        # The join must fail.
        with self.assertRaises(RuntimeError) as caught:
            # Attempt the join.
            self.join('pmtchange.ts', '.mp4')
        # The reason is given.
        self.assertIn('tracks differ', str(caught.exception))
        # The user is told nothing was written.
        self.assertIn('nothing was saved', str(caught.exception))
        # No temporary '.meedya-splice-' folders remain anywhere under the test folder.
        self.assertEqual(list(self.folder.glob('**/.meedya-splice-*')), [])

    # Scenario: joins whose second recording has a different picture shape (4:3 then 16:9, in
    # MPEG-2 and H.264) must keep every packet and, in MP4 and MOV, describe both shapes in the
    # sample table (two sample descriptions). A failure means the second part is shown with
    # the first part's shape.
    def test_recordings_of_different_picture_shapes_are_joined_and_each_shape_is_kept(self):
        # MPEG-2 and H.264 versions.
        for name, first, second in (('shape.ts', 'a.ts', 'wide.ts'), ('hshape.ts', 'h1.ts', 'hwide.ts')):
            # Each container.
            for extension in ('.mkv', '.mp4', '.mov'):
                # Report each combination.
                with self.subTest(name=name, extension=extension):
                    # Run the join.
                    out, message = self.join(name, extension)
                    # The message says two recordings were joined.
                    self.assertIn('2 recordings joined', message)
                    # No leftovers.
                    self.assertFalse([path for path in out.parent.iterdir() if path != out])
                    # Packet hashes of recording one, recording two and the output.
                    wanted, other, got = (packet_lists(self.folder / first), packet_lists(self.folder / second),
                                          packet_lists(out))
                    # Check packet counts first, stream by stream.
                    # Every packet of both recordings is there once, track for track.
                    # Expected counts: both recordings' packets added per stream...
                    self.assertEqual([len(wanted[stream]) + len(other[stream]) for stream in sorted(wanted)],
                                     [len(got[stream]) for stream in sorted(got)])
                    # Only the MPEG-2 case also compares packet contents (for H.264 the packets may be re-wrapped).
                    if name == 'shape.ts':
                        # Each stream.
                        for stream in wanted:
                            # Packet contents equal in order.
                            self.assertEqual(wanted[stream] + other[stream], got[stream], f'stream {stream}')
                    # Durations add up...
                    self.assertAlmostEqual(seconds(out), seconds(self.folder / first) + seconds(self.folder / second),
                                           # ...within 0.15 seconds.
                                           delta=0.15)
                    # Sample tables exist only in MP4 and MOV.
                    if extension != '.mkv':
                        # Helper that reads the picture-shape (sample description) tables of MP4 files.
                        import picture_shapes
                        # Open the output for reading.
                        with open(out, 'rb') as file:
                            # Read the moov box contents.
                            _, _, movie = library.mp4_movie_index(file)
                        # Take track 0 (the video).
                        _, track = picture_shapes._track_of(movie, 0)
                        # Read the sample table: chunk offsets, sample sizes, which description each sample uses, and the descriptions.
                        offsets, sizes, described, entries = picture_shapes.sample_table(picture_shapes._tables(track)[1])
                        # Two descriptions: one per picture shape.
                        self.assertEqual(len(entries), 2)
                        # Both descriptions (numbered from 1) are used by samples.
                        self.assertEqual(sorted(set(described)), [1, 2])

    # Scenario: in the joined MP4 the first sound and first picture start together (within
    # 0.2 s) and the second recording's first sound is within 50 ms of its first key picture.
    # A failure means lip sync is lost in the second part.
    def test_sound_stays_in_step_with_its_pictures_in_each_part(self):
        # Join the shape-change splice to MP4.
        out, _ = self.join('shape.ts', '.mp4')
        # First packet time of picture and of sound.
        starts = []
        # Stream 0 is video, stream 1 is sound.
        for stream in (0, 1):
            # Ask ffprobe for the first packet time of this stream (-read_intervals '%+#1' reads one packet) and keep the first value.
            starts.append(float(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(stream), '-show_entries',
                                                'packet=pts_time', '-of', 'csv=p=0', '-read_intervals', '%+#1',
                                                str(out)], capture_output=True, text=True).stdout.split()[0].strip(',')))
        # Picture and sound start within 0.2 s of each other.
        self.assertLess(abs(starts[0] - starts[1]), 0.2)
        # Next: find where the second recording starts, and the sound packet nearest to it.
        # The second part starts together: its first sound is within a frame of the second recording's start.
        # Times of all key pictures (flag K), from ffprobe's csv lines...
        pictures = [float(line.split(',')[0]) for line in subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', '0', '-show_entries', 'packet=pts_time,flags', '-of',
             'csv=p=0', str(out)], capture_output=True, text=True).stdout.splitlines() if 'K' in line]
        # ...and times of all sound packets.
        sound = [float(line.split(',')[0]) for line in subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', '1', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0',
             str(out)], capture_output=True, text=True).stdout.splitlines()]
        # The earliest key picture more than 3.5 s after the start is the second recording's first picture.
        second_start = min(time for time in pictures if time > starts[0] + 3.5)
        # Some sound packet begins within 50 ms of it.
        self.assertLess(min(abs(time - second_start) for time in sound), 0.05)


# Protects (P31): a transport stream holding several programmes (channels) is saved as one
# file per programme, each with its own tracks and name, the user may pick a subset, an
# existing file name stops the job before writing, and the app's chooser and the worker
# agree on the key name. A failure means channels are mixed or overwritten. Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class ProgrammeTests(unittest.TestCase):
    """P31: a transport stream with several programmes is saved as one file per programme."""

    @classmethod
    # Generates one two-programme stream once.
    def setUpClass(cls):
        # Temporary folder object.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # A transport stream with programme One (video and one AC-3) and programme Two (video and two AC-3).
        fixtures.make_programmes(cls.folder / 'multi.ts')

    @classmethod
    # Deletes the folder.
    def tearDownClass(cls):
        # Remove the folder.
        cls.holder.cleanup()

    # Helper: returns ([(kind, codec) per media track], text of the format and programme tags)
    # for a file. Runs ffprobe.
    def names(self, path):
        # Probe the file.
        movie = worker.probe(path)
        # Ask ffprobe for the file-level tags and programme tags as JSON text (not parsed, only searched).
        tags = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags:program_tags', '-of', 'json',
                               str(path)], capture_output=True, text=True).stdout
        # Pairs for video, audio and similar tracks (data tracks are skipped by media_tracks), plus the tag text.
        return [(stream['codec_type'], stream['codec_name']) for stream in plain_copy.media_tracks(movie)], tags

    # Helper: plain copy of multi.ts into a new folder; extra options such as programmes=[2]
    # are passed on. Returns (folder, progress lines).
    def run_copy(self, extension, **options):
        # A fresh output folder.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Collects progress lines.
        lines = []
        # Run the copy; one file per programme is written into the folder.
        worker.copy_plain(self.folder / 'multi.ts', folder / f'multi{extension}', lines.append, **options)
        # Hand back the folder and lines.
        return folder, lines

    # Scenario: both programmes are saved. Programme One goes to multi.<ext>, Two to
    # 'multi - Two.<ext>', with the right tracks and name tags in each. A failure means
    # programmes are merged, misnamed or given the wrong tracks.
    def test_every_programme_gets_its_own_file_with_its_own_tracks_and_name(self):
        # Each container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Copy every programme.
                folder, lines = self.run_copy(extension)
                # Names of the files written, sorted.
                files = sorted(path.name for path in folder.iterdir())
                # Exactly two files (sorted order puts the space-and-dash name first).
                self.assertEqual(files, [f'multi - Two{extension}', f'multi{extension}'])
                # Tracks and tags of programme One's file.
                first, tags = self.names(folder / f'multi{extension}')
                # Tracks and tags of programme Two's file.
                second, other = self.names(folder / f'multi - Two{extension}')
                # One has video and one sound track.
                self.assertEqual(first, [('video', 'mpeg2video'), ('audio', 'ac3')])
                # Two has video and two sound tracks.
                self.assertEqual(second, [('video', 'mpeg2video'), ('audio', 'ac3'), ('audio', 'ac3')])
                # The first file is tagged with its own programme name.
                self.assertIn('One', tags)
                # The second file with its own.
                self.assertIn('Two', other)
                # The first file does not carry the other programme's name.
                self.assertNotIn('Two', tags)
                # The log says two programmes were found.
                self.assertTrue(any('2 programmes' in line for line in lines))

    # Scenario: only programme 2 is asked for. One file, named multi.mkv (no suffix, since it
    # is the only one), with three tracks and programme Two's name.
    def test_the_user_may_pick_only_some(self):
        # Copy only programme number 2.
        folder, _ = self.run_copy('.mkv', programmes=[2])
        # One file with the plain name.
        self.assertEqual([path.name for path in folder.iterdir()], ['multi.mkv'])
        # Its tracks and tags.
        tracks, tags = self.names(folder / 'multi.mkv')
        # Video and two sound tracks, as programme Two has.
        self.assertEqual(len(tracks), 3)
        # Tagged with programme Two's name.
        self.assertIn('Two', tags)

    # Scenario: 'multi - Two.mkv' already exists. The copy must raise and leave that file alone
    # and write nothing else, so a user's file is never overwritten halfway through.
    def test_a_name_that_is_taken_stops_before_anything_is_written(self):
        # A fresh empty folder.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Create the clashing file, containing one byte.
        (folder / 'multi - Two.mkv').write_bytes(b'x')
        # The copy must refuse.
        with self.assertRaises(RuntimeError):
            # Attempt the copy, ignoring progress.
            worker.copy_plain(self.folder / 'multi.ts', folder / 'multi.mkv', lambda line: None)
        # Only the pre-existing file is there; multi.mkv was not written.
        self.assertEqual([path.name for path in folder.iterdir()], ['multi - Two.mkv'])

    # Scenario: the inspection of multi.ts lists programmes One and Two with just a number and a
    # name each, and the queue inspection carries the same list for the app's chooser.
    def test_the_inspection_lists_the_channels_for_the_chooser(self):
        # Get the programme list.
        listed = worker.inspection_programmes(worker.probe(self.folder / 'multi.ts'), self.folder / 'multi.ts')
        # Both names, in order.
        self.assertEqual([item['name'] for item in listed], ['One', 'Two'])
        # Each entry has exactly the keys number and name.
        self.assertEqual(set(listed[0]), {'number', 'name'})
        # The full queue inspection.
        inspection = worker.queue_inspection(worker.probe(self.folder / 'multi.ts'), self.folder / 'multi.ts')
        # It carries the same list.
        self.assertEqual(inspection['programmes'], listed)

    # Scenario: pinned source text. The Swift app and the Python worker must use the same job
    # key 'programmes'. A failure means the app's programme choice is ignored by the worker.
    # NOTE: this reads source files as text, so a reformatting of those lines could break it.
    def test_the_swift_chooser_sends_the_key_the_worker_reads(self):
        # Read the app's Swift source as text.
        swift = app_source()
        # The job request declares an optional list of programme numbers.
        self.assertIn('let programmes: [Int]?', swift)
        # The inspection result declares an optional list of programme choices.
        self.assertIn('let programmes: [ProgrammeChoice]?', swift)
        # The worker reads the same key from the job.
        self.assertIn("job.get('programmes')", (Path(worker.__file__)).read_text())

    # Scenario: asking for programme 99, which does not exist, must raise RuntimeError instead of
    # silently writing nothing.
    def test_a_choice_that_matches_nothing_is_refused(self):
        # Expect the refusal.
        with self.assertRaises(RuntimeError):
            # Ask for a programme that is not in the file.
            self.run_copy('.mkv', programmes=[99])


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
