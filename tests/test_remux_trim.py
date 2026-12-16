# Optional trim in the Remux workflow (plan docs/plans/remux-trim.md, D-154 to D-157).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: end-to-end tests of the "trim" option on a remux job (cut a section out of one clip and remux it into a new
# file). The tests make small clips with FFmpeg and MKVToolNix, run the worker, and check the new file, that the
# original is untouched, that nothing is left behind after a failure, and that sound flags, attachments, subtitles and
# chapters are kept or the job is refused. A final group reads the Swift app's source to prove the app and the worker
# agree on the job format. Most classes are skipped when FFmpeg or MKVToolNix is missing.

"""Generated clips only; real FFmpeg and MKVToolNix; nothing is played and no owner file is read.

Package T1: a one-clip join, made as a step of a larger job, says where the section really began and ended.
Package T2: a remux job with a trim cuts first and remuxes the cut section, as one job, into a new file only.
Package T5: sound is checked before and after (flags, profile, layout, lossless decode, Auro-3D, MP4 sound boxes).
The DTS-ES, 96/24 and DTS-HD frames, the Dolby Atmos label (dec3) and the ambisonic marking (SA3D) used here are
SYNTHETIC: header bits or boxes set by hand in generated files. They test that the app keeps or refuses them; they say
nothing about how real recordings look, and none was available.
"""
# hashlib computes SHA-256 fingerprints, used to prove an original file was not changed.
import hashlib
# subprocess runs FFmpeg and ffprobe directly in a few tests.
import subprocess
# json reads ffprobe's JSON output.
import json
# re finds progress values in the worker's printed text and field names in Swift source.
import re
# io.StringIO captures what the worker prints.
import io
# Fraction gives exact times so cut points are compared without rounding error.
from fractions import Fraction
# Path gives object-style file paths.
from pathlib import Path
# sys is used to extend the import path.
import sys
# tempfile gives throw-away folders for generated media.
import tempfile
# unittest is the standard test framework.
import unittest
# patch temporarily replaces worker functions with test doubles.
from unittest.mock import patch

# Put src/ first so the repository's modules import without installing them.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path so the sibling helper modules import by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Builders for small test clips and a runner for external tools.
import media_fixtures as media
# The worker module that runs remux and join jobs.
import remux_helper as worker
# Reads Dolby and DTS flags out of an audio stream's frames.
import audio_flags
# Reads and corrects the STREAMINFO block of a FLAC track.
import flac_streaminfo
# Reads PGS subtitle display sets.
import pgs_sets
# Keeps the attached files (fonts and so on) of an MKV through a trim.
import trim_attachments
# Generates the special sound that Auro-3D detection looks for.
import auro_fixtures as auro
# Reads the sound boxes of an MP4.
import mp4_audio_boxes
# The trim rules module (refusals and chapter retiming).
import remux_trim
# struct packs numbers into the big-endian bytes MP4 boxes use.
import struct

# True when FFmpeg with x264 and MKVToolNix's mkvmerge are both present; the media tests are skipped otherwise.
READY = bool(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'))


# Runs a worker function with its run log and printed progress out of the way. Returns (the function's result, the
# captured output). A SystemExit (the worker's way of failing) is turned into an AssertionError carrying the last 3000
# characters of output, so a failed fixture step shows why.
def quietly(function, *arguments, **keywords):
    """Run a worker function with its log and its progress lines out of the way."""
    # The backslash-continued with-statement below has no comments inside it, as a comment cannot sit in a continuation.
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
        # Call the function and return its result with the capture buffer.
        try:
            # Both are returned so tests can read the printed text afterwards.
            return function(*arguments, **keywords), printed
        # A worker failure exits the process; turn that into a test failure with the output.
        except SystemExit:
            # Show the last 3000 characters of what the worker printed.
            raise AssertionError(printed.getvalue()[-3000:])


# Class: protects the facts a one-clip cut reports back to a larger job (package T1). If these fail, a bigger job that
# uses a cut as a step would not know where the section truly began, and could report progress or layout wrongly.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class CutFactsTests(unittest.TestCase):
    # Runs once: makes the shared scratch folder, removed when the class finishes.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path for the tests.
        cls.folder = Path(folder.name)

    # Helper: makes an H.264 clip in the given container and cuts 1.2 s to 3 s out of it as a nested, staged join step.
    # Returns (output path, the facts the worker reports, the captured output).
    def one_clip(self, extension, name='cut'):
        # A 4 s clip with a keyframe each second (the fixture default).
        clip = media.make_clip(self.folder / f'{name}-clip.{extension}', media.H264, 0)
        # Where the cut result goes.
        out = self.folder / f'{name}.{extension}'
        # nested=True and staged=True make the join behave as a step of a larger job; the facts are its return value.
        facts, printed = quietly(worker.run_join_job, {'sources': [str(clip)], 'destination': str(out),
                                                       'trims': [{'start': '1.2', 'end': '3'}]}, nested=True, staged=True)
        # Hand back all three for the caller to assert on.
        return out, facts, printed

    # Scenario: cut 1.2 s to 3 s out of a clip in MKV, MP4 and MOV. Expects the section to be reported as beginning at
    # the keyframe at 1 s (not 1.2 s) and ending at 3 s, with method keyframe, and no "finished" progress line.
    # A failure means the larger job would be told the wrong start, or would stop its progress bar early.
    def test_a_one_clip_cut_says_where_it_began_and_ended_in_each_container(self):
        # Every container the worker writes.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension):
                # Make and cut.
                out, facts, printed = self.one_clip(extension)
                # The output file exists.
                self.assertTrue(out.is_file())
                # 1.2 s is between keyframes (one a second), so the section begins at the keyframe before it.
                self.assertEqual(facts['sections'], [{'seen': Fraction(1), 'until': Fraction(3)}])
                # The start method used for the section.
                self.assertEqual(facts['methods'], ['keyframe'])
                # A step of a larger job never reports the whole job as finished.
                self.assertNotIn('MEEDYA_PROGRESS=1.000', printed.getvalue())

    # Scenario: watch optimise_layout (the "fast start" step) during a staged cut. Expects it is never called on the
    # finished file. A failure means the finished cut would be laid out twice, which is wasted time and a rewrite risk.
    def test_a_staged_cut_is_not_made_fast_start(self):
        # Replace the layout step with a recording mock.
        with patch.object(worker, 'optimise_layout') as optimise:
            # Run a staged MP4 cut with the name 'plain'.
            self.one_clip('mp4', 'plain')
        # The export inside the join lays out its own intermediate file; the finished cut is not laid out again.
        self.assertNotIn('plain.mp4', [call.args[0].name for call in optimise.call_args_list])


# Builds a remux job dictionary the way the app sends it: one source, one destination, with defaults for the options
# the tests do not care about. More keyword arguments override or add keys (for example trim=...).
def remux_job(source, destination, **more):
    # Defaults: keep subtitles, no AAC conversion, no audio changes, no title edits.
    job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': {},
           'titles': False}
    # Apply the caller's overrides.
    job.update(more)
    # Give the finished job back.
    return job


# Runs a remux job inside this process. Returns (printed text, True if it ended in failure). The run log is silenced,
# stdout is captured, and failure reports are collected into the text so the tests can search the reason.
def run_job(job):
    """Run a remux job in this process. Returns (printed text, whether it ended in failure)."""
    # A buffer for printed output and a list for failure reports.
    printed, failures = io.StringIO(), []
    # No comments inside this statement because its first line ends with a backslash.
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', printed), \
            patch.object(worker, 'report_failure', lambda stage, error: failures.append(f'{stage}: {error}')):
        # Run, treating SystemExit as the worker's failure signal.
        try:
            # batch=True makes the worker behave as it does in a queued batch.
            worker.run_native_job(job, batch=True)
            # Success: the output so far and "not failed".
            return printed.getvalue(), False
        # The worker exits the process on failure.
        except SystemExit:
            # Output plus the failure reports, and "failed".
            return printed.getvalue() + '\n'.join(failures), True


# SHA-256 of a file's bytes as hex text. Used to prove an original was not modified. Reads the whole file into memory.
def sha(path):
    # read_bytes loads the file; hexdigest gives the 64-character text form.
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Duration of a media file in seconds (a float), asked of ffprobe. Raises CalledProcessError if ffprobe fails.
def duration(path):
    # csv=p=0 prints just the number, with no section name.
    return float(media.run(media.shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format=duration', '-of',
                           'csv=p=0', path).decode())


# Names of working files the app leaves in a folder (entries starting '.meedya'). An empty list means a clean folder.
def leftovers(folder):
    # sorted gives a stable order for comparison.
    return sorted(entry.name for entry in Path(folder).iterdir() if entry.name.startswith('.meedya'))


# Class: the main trimmed-remux behaviour (package T2). It protects the promise that a trim cuts first and then remuxes
# the section into a NEW file, never touches the original, reports steadily increasing progress, and cleans up.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class TrimmedRemuxTests(unittest.TestCase):
    # Runs once: makes a 4 s source clip in each container, a job counter, and a shared scratch folder.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path for the tests.
        cls.folder = Path(folder.name)
        # One H.264 clip per container, built from the same fixture.
        cls.clips = {extension: media.make_clip(cls.folder / f'source.{extension}', media.H264, 0)
                     for extension in ('mkv', 'mp4', 'mov')}
        # Counts the job folders handed out by place().
        cls.counter = 0

    # Helper: creates and returns a fresh numbered folder, so each job's output and leftovers are examined alone.
    def place(self):
        # type(self).counter changes the class attribute (not an instance copy) so numbers are unique across tests.
        type(self).counter += 1
        # A new folder name based on the number.
        folder = self.folder / f'job-{self.counter}'
        # Create it; a duplicate name would raise.
        folder.mkdir()
        # Hand it back.
        return folder

    # Scenario: trim 1.2 s to 3 s from each container. Expects a new file about 2 s long, the original byte-identical,
    # no working files left, and progress values that never go backwards and end at 1.0. A failure means the trim
    # damages the source, leaves debris, or shows a jumpy progress bar.
    def test_a_trim_cuts_first_and_remuxes_the_section_into_a_new_file_in_each_container(self):
        # Each container in turn.
        for extension, clip in self.clips.items():
            # Report each separately.
            with self.subTest(extension):
                # A fresh folder, and the original's fingerprint taken before the job.
                folder, before = self.place(), sha(clip)
                # The trimmed name keeps the container.
                destination = folder / f'source_trimmed.{extension}'
                # Run the job with a trim from 1.2 s to 3 s.
                printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.2', 'end': '3'}))
                # The job must not fail; show the last 2500 characters if it does.
                self.assertFalse(failed, printed[-2500:])
                # The new file exists.
                self.assertTrue(destination.is_file())
                # The section is about 2 s (3 - 1; the cut snaps to the keyframe at 1 s).
                self.assertAlmostEqual(duration(destination), 2.0, delta=0.1)
                # The original is unchanged.
                self.assertEqual(sha(clip), before)
                # No working files remain.
                self.assertEqual(leftovers(folder), [])
                # All MEEDYA_PROGRESS values the worker printed, as numbers.
                fractions = [float(value) for value in re.findall(r'MEEDYA_PROGRESS=([0-9.]+)', printed)]
                # Already sorted means the percentage never went back.
                self.assertEqual(fractions, sorted(fractions), 'the percentage went back')
                # The last report is 100 per cent.
                self.assertEqual(fractions[-1], 1.0)

    # Scenario: a trim that is missing, empty, or has blank start and end. Expects the old whole-file path: the cut step
    # is never called, the output is the full 4 s and no "Trim:" line is printed. A failure means a blank trim box in the
    # app would needlessly re-cut or shorten the file.
    def test_a_blank_start_and_end_is_no_trim_and_takes_today_path(self):
        # Three shapes of "no trim": absent, blank text, and an empty dictionary.
        for trim in (None, {'start': '', 'end': ''}, {}):
            # Report each separately.
            with self.subTest(trim=trim):
                # A fresh folder and output name.
                folder = self.place()
                destination = folder / 'whole.mkv'
                # A plain job for the MKV source.
                job = remux_job(self.clips['mkv'], destination)
                # Add the trim key only when this case has one.
                if trim is not None:
                    job['trim'] = trim
                # Make the cut step explode if it is ever called.
                with patch.object(worker, 'cut_for_trim', side_effect=AssertionError('cut')) as cut:
                    # Run the job.
                    printed, failed = run_job(job)
                # The job succeeded.
                self.assertFalse(failed, printed[-2500:])
                # The cut step was never reached.
                cut.assert_not_called()
                # The whole 4 s file was made.
                self.assertAlmostEqual(duration(destination), 4.0, delta=0.1)
                # No trim message in the output.
                self.assertNotIn('Trim:', printed)

    # Scenario: jobs that ask for something a trim cannot do (replace the original, trash the original, sound-only
    # output, WebM, a library package). Expects each to fail at once with its reason, "Nothing was changed", the
    # original unchanged, and no output or working files. A failure means a bad request could damage the original or
    # leave junk.
    def test_the_job_is_refused_before_anything_is_written(self):
        # An MP4 source used by every case.
        clip = self.clips['mp4']
        # Name of the case mapped to (job, text expected in the explanation).
        cases = {
            # Overwriting the source with a trim would destroy the full file.
            'replace the original': (remux_job(clip, clip, trim={'start': '1', 'end': '2'}, overwrite=True),
                                     'always a new file'),
            # Trashing the source after export is refused for the same reason.
            'move the original to the Trash': (remux_job(clip, self.place() / 'a.mp4', trim={'start': '1', 'end': '2'},
                                                         trash_source_after_export=True), 'always a new file'),
            # A sound-only container (.m4a) has no picture section to cut.
            'a sound-only output': (remux_job(clip, self.place() / 'a.m4a', trim={'start': '1', 'end': '2'}),
                                    'can be made only into MKV, MP4 or MOV'),
            # WebM is not an allowed trim output.
            'WebM': (remux_job(clip, self.place() / 'a.webm', trim={'start': '1', 'end': '2'}),
                     'can be made only into MKV, MP4 or MOV'),
            # A library package is a different output shape that a trim cannot make.
            'a library package': (remux_job(clip, self.place() / 'a.mp4', trim={'start': '1', 'end': '2'}, package=True),
                                  'library package'),
        }
        # Run every case.
        for name, (job, reason) in cases.items():
            # Report each separately.
            with self.subTest(name):
                # Where the output would have been written.
                destination = Path(job['destination'])
                # Fingerprint of the source before the job.
                before = sha(clip)
                # Run the job.
                printed, failed = run_job(job)
                # It must fail.
                self.assertTrue(failed)
                # The explanation names the reason.
                self.assertIn(reason, printed)
                # And tells the user nothing was changed.
                self.assertIn('Nothing was changed', printed)
                # The source is byte-identical.
                self.assertEqual(sha(clip), before)
                # For jobs that did not name the source as destination, nothing was written.
                if destination != clip:
                    # The output does not exist.
                    self.assertFalse(destination.exists())
                    # And no working files remain next to where it would be.
                    self.assertEqual(leftovers(destination.parent), [])

    # Scenario: a made-up list of audio tracks of five codecs. Expects exactly three refusal sentences (IAMF, Apple
    # spatial audio, speex) and no refusal for PCM or E-AC-3. A failure means a track that cannot be cut safely would
    # be cut, or an ordinary track refused.
    def test_sound_that_cannot_be_cut_safely_is_refused_with_the_reason(self):
        # A hand-made ffprobe-like description; no media file is needed.
        movie = {'streams': [{'codec_type': 'audio', 'index': 1, 'codec_name': 'iamf'},
                             {'codec_type': 'audio', 'index': 2, 'codec_name': 'apac'},
                             {'codec_type': 'audio', 'index': 3, 'codec_name': 'speex'},
                             {'codec_type': 'audio', 'index': 4, 'codec_name': 'pcm_s24le'},
                             {'codec_type': 'audio', 'index': 5, 'codec_name': 'eac3'}]}
        # Ask the trim rules which tracks block the cut.
        lines = remux_trim.audio_refusals(movie)
        # Three of the five block.
        self.assertEqual(len(lines), 3)
        # First sentence is about IAMF.
        self.assertIn('IAMF', lines[0])
        # Second is about Apple spatial audio (apac).
        self.assertIn('Apple spatial audio', lines[1])
        # Third names speex.
        self.assertIn('speex', lines[2])

    # Scenario: the cut stage fails (SystemExit), then the remux stage fails (RuntimeError, standing for a Stop).
    # Expects each to end the job with no output, no working files, and the original unchanged. A failure means a
    # failure or Stop in either stage leaves partial files or hurts the source.
    def test_a_failure_or_a_stop_in_either_stage_leaves_no_file_and_the_original_untouched(self):
        # An MKV source.
        clip = self.clips['mkv']
        # (label, worker function to break, the error it raises).
        for name, target, error in (('cut', 'run_join_job', SystemExit(1)), ('remux', 'remux', RuntimeError('stopped'))):
            # Report each stage separately.
            with self.subTest(name):
                # A fresh folder and the source fingerprint.
                folder, before = self.place(), sha(clip)
                # Planned output path.
                destination = folder / 'a.mkv'
                # Make the chosen worker function raise the error.
                with patch.object(worker, target, side_effect=error):
                    # Run the job with a trim.
                    printed, failed = run_job(remux_job(clip, destination, trim={'start': '1', 'end': '3'}))
                # It failed.
                self.assertTrue(failed)
                # No output.
                self.assertFalse(destination.exists())
                # No working files.
                self.assertEqual(leftovers(folder), [])
                # Source unchanged.
                self.assertEqual(sha(clip), before)

    # Scenario: an MP4 stamped with a creation date, trimmed. Expects the trimmed file to carry the same date. A
    # failure means trimming loses the recording date that libraries sort by.
    def test_the_trimmed_file_keeps_the_recording_date(self):
        # Source with a date.
        clip = self.folder / 'dated.mp4'
        # Copy the streams and set the creation_time tag.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', self.clips['mp4'], '-c', 'copy', '-metadata',
                  'creation_time=2024-05-06T07:08:09Z', clip)
        # A fresh job folder.
        folder = self.place()
        # Planned output.
        destination = folder / 'dated_trimmed.mp4'
        # Run the trim.
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1', 'end': '3'}))
        # No failure.
        self.assertFalse(failed, printed[-2500:])
        # Read the format-level tags from the result.
        found = json.loads(media.run(media.shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format_tags',
                                     '-of', 'json', destination))['format']['tags']
        # The date text must start with the original time (fractions of a second may follow).
        self.assertTrue(found['creation_time'].startswith('2024-05-06T07:08:09'), found)


# Makes a short audio-only file (5 s of noise) with FFmpeg in the given codec and channel layout. Retries up to 8 times
# for the DTS encoder only ('dca'), which is occasionally flaky; any other codec, or the last attempt, re-raises the
# error. Returns the path.
def encode_audio(path, codec, layout, *options):
    # Up to eight tries.
    for attempt in range(8):
        # Try to encode.
        try:
            # anoisesrc is synthetic noise; aformat picks the channel layout; -strict -2 allows experimental encoders.
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:d=5', '-af',
                      f'aformat=channel_layouts={layout}', '-c:a', codec, *options, '-strict', '-2', path)
            # Success.
            return Path(path)
        # FFmpeg exited with an error.
        except media.subprocess.CalledProcessError:
            # Only the DTS encoder is retried, and not after the eighth try.
            if codec != 'dca' or attempt == 7:
                # Surface the real failure.
                raise


# Makes a clip with pictures and the given audio input. audio is the list of FFmpeg arguments for the sound input, whose
# LAST item is a list of output options (for example ['-c:a', 'copy']). Pictures are 320x180 at 30 per second with a
# keyframe each second and no scene-cut keyframes, so cut points are predictable. Returns the path.
def with_picture(path, *audio, seconds=5):
    """A clip with pictures (a keyframe each second) and the given audio input and options."""
    # audio[:-1] are the input arguments, audio[-1] the output options; -t limits the length; bitexact keeps output reproducible.
    media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=30:d={seconds}', *audio[:-1],
              '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-g', '30', '-keyint_min', '30', '-sc_threshold', '0',
              '-pix_fmt', 'yuv420p', *audio[-1], '-t', seconds, '-fflags', '+bitexact', path)
    # Give the path back.
    return Path(path)


# The set of human-readable audio flag descriptions found in the first audio track's frames (stream 1) of a file.
def final_flags(path, codec):
    # Read the raw flags from the stream's frames using FFmpeg and ffprobe.
    found = audio_flags.stream_flags(media.FFMPEG, path, 1, codec, ffprobe=media.shutil.which('ffprobe'))
    # Turn each flag key into its plain-English name; a set ignores order and repeats.
    return {audio_flags.describe(key) for key in found}


# Class: sound flags (Dolby and DTS), lossless sound and Auro-3D across a trim (package T5). It protects the promise
# that a trim never silently drops a flag that matters for playback: the flag is kept, or the job is refused.
@unittest.skipUnless(READY and media.has_encoder('dca'), 'FFmpeg with x264 and the DTS encoder is needed')
class TrimmedSoundTests(unittest.TestCase):
    # Runs once: makes the scratch folder and a counter for case folders.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Counter for place().
        cls.count = 0

    # Helper: creates and returns a fresh numbered folder for one case.
    def place(self):
        # Change the class attribute so numbers stay unique across tests.
        type(self).count += 1
        # New folder name.
        folder = self.folder / f'case-{self.count}'
        # Create it.
        folder.mkdir()
        # Hand it back.
        return folder

    # Helper: trims 1.5 s to 4 s out of a clip into the given container. Returns (output path, printed text, failed).
    def trimmed(self, clip, extension, **more):
        # Output inside a fresh case folder.
        destination = self.place() / f'out.{extension}'
        # Extra job keys (for example auro_detected) come through **more.
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.5', 'end': '4'}, **more))
        # Hand all three back.
        return destination, printed, failed

    # Scenario: build tracks that carry seven different flags (Dolby Surround, Surround EX, Headphone in AC-3 and
    # E-AC-3, DTS-ES, DTS-HD), trim each into MKV, MP4 and MOV. Expects either the same single flag afterwards and the
    # text "copied exactly", or a clean refusal that writes nothing. A failure means a flag is dropped without notice.
    def test_dolby_and_dts_flags_survive_a_trim_in_each_container(self):
        # Folder for the raw audio files.
        raw = self.folder / 'raw'
        raw.mkdir()
        # A plain 5.1 DTS core stream, kept as bytes to be edited into variants.
        core = encode_audio(raw / 'core.dts', 'dca', '5.1', '-b:a', '768k').read_bytes()
        # DTS-ES variant: header bits set by hand (SYNTHETIC).
        (raw / 'es.dts').write_bytes(audio_flags_es(core))
        # DTS-HD variant: extension substream marker added after each core frame by hand (SYNTHETIC).
        (raw / 'hd.dts').write_bytes(audio_flags_hd(core))
        # Map (codec, expected flag name) to the audio file that should carry that flag.
        sources = {
            # -dsur_mode 2 sets "Dolby Surround" in the AC-3 header.
            ('ac3', 'Dolby Surround (Pro Logic)'): encode_audio(raw / 's.ac3', 'ac3', 'stereo', '-dsur_mode', '2'),
            # -dsurex_mode 2 marks Dolby Surround EX in 5.1.
            ('ac3', 'Dolby Surround EX'): encode_audio(raw / 'x.ac3', 'ac3', '5.1', '-dsurex_mode', '2'),
            # -dheadphone_mode 2 marks Dolby Headphone.
            ('ac3', 'Dolby Headphone'): encode_audio(raw / 'h.ac3', 'ac3', 'stereo', '-dheadphone_mode', '2'),
            # The same Surround flag in E-AC-3.
            ('eac3', 'Dolby Surround (Pro Logic)'): encode_audio(raw / 's.eac3', 'eac3', 'stereo', '-dsur_mode', '2'),
            # Surround EX in E-AC-3.
            ('eac3', 'Dolby Surround EX'): encode_audio(raw / 'x.eac3', 'eac3', '5.1', '-dsurex_mode', '2'),
            # DTS-ES discrete 6.1 flag.
            ('dts', 'DTS extension XCh (DTS-ES discrete 6.1)'): raw / 'es.dts',
            # DTS-HD extension substream flag.
            ('dts', 'DTS-HD extension substream'): raw / 'hd.dts',
        }
        # One pass per flag.
        for (codec, expected), audio in sources.items():
            # Wrap the audio in an MKV with pictures, copying the sound as it is.
            clip = with_picture(self.folder / f'{audio.name}.mkv', '-i', audio, ['-c:a', 'copy'])
            # Try every output container.
            for extension in ('mkv', 'mp4', 'mov'):
                # Report each combination separately.
                with self.subTest(codec=codec, flag=expected, output=extension):
                    # Trim into the container.
                    destination, printed, failed = self.trimmed(clip, extension)
                    # A refusal is allowed, but only a clean one.
                    if failed:
                        # Print the last line of the reason so a run shows which combinations are refused.
                        print(f'  REFUSED {codec} {expected} -> {extension}: {printed.strip().splitlines()[-1][:160]}')
                        # A container that cannot hold this sound says so and writes nothing; it never drops a flag.
                        self.assertFalse(destination.exists())
                        # The success message must not appear.
                        self.assertNotIn('Trimmed and remuxed', printed)
                        # Go to the next combination.
                        continue
                    # Success: exactly the expected flag is in the new file.
                    self.assertEqual(final_flags(destination, codec), {expected})
                    # The worker states the sound was copied exactly.
                    self.assertIn('copied exactly', printed)

    # Scenario: make a TrueHD track (skipped when this FFmpeg cannot) and trim it into MKV. Expects either a finished
    # file stating "copied exactly" or a clean refusal with no file, and prints which happened. This is a measurement
    # for issue #325, not a promise: a failure means the outcome is neither a good file nor a clean refusal.
    def test_a_generated_truehd_track_is_trimmed_to_mkv_and_the_outcome_is_stated(self):
        # #325: the README said TrueHD often cannot be trimmed. Measured here on a generated track (not owner media).
        audio = self.folder / 'g.thd'
        # Try to make 8 s of 6-channel TrueHD from a sine tone.
        made = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=8',
                               '-ac', '6', '-c:a', 'truehd', '-strict', '-2', str(audio)], capture_output=True)
        # Skip (not fail) when the encoder is unavailable.
        if made.returncode != 0:
            self.skipTest('this FFmpeg cannot make TrueHD')
        # Wrap in an MKV with pictures.
        clip = with_picture(self.folder / 'g-thd.mkv', '-i', audio, ['-c:a', 'copy'])
        # Trim into MKV.
        destination, printed, failed = self.trimmed(clip, 'mkv')
        # Show the outcome in the test log.
        print('  TRUEHD trim to mkv:', 'refused' if failed else 'done', printed.strip().splitlines()[-1][:160])
        # Success branch.
        if not failed:
            # The file exists.
            self.assertTrue(destination.exists())
            # And the sound was copied exactly.
            self.assertIn('copied exactly', printed)
        # Refusal branch.
        else:
            # A refusal writes nothing.
            self.assertFalse(destination.exists())

    # Scenario: after the cut, make the flag reader report the wrong flag for the new file (by faking stream_flags for
    # paths inside the job's working folder). Expects the job to stop, name the lost flag, say nothing was changed and
    # leave no file. A failure means the final flag check no longer protects the user.
    def test_a_flag_that_the_new_file_lacks_stops_the_job_and_nothing_is_saved(self):
        # An AC-3 track flagged Dolby Surround.
        audio = encode_audio(self.folder / 'lost.ac3', 'ac3', 'stereo', '-dsur_mode', '2')
        # In an MKV with pictures.
        clip = with_picture(self.folder / 'lost.mkv', '-i', audio, ['-c:a', 'copy'])
        # Keep the real reader so the fake can delegate.
        real = audio_flags.stream_flags

        # Fake reader with the real signature. For files in a working folder (path contains 'meedya-job') it reports a
        # flag set without the Surround mode; otherwise it gives the real answer.
        def lose(ffmpeg, path, index, codec, limit=None, ffprobe='ffprobe', seconds=None):
            # Real answer (also needed so the real reader runs on every path).
            found = real(ffmpeg, path, index, codec, limit, ffprobe, seconds)
            # Backslash line continuation below: the whole conditional expression is one statement.
            return {(('acmod', 2), ('dheadphonmod', None), ('dsurexmod', None), ('dsurmod', 1)): 1} \
                if 'meedya-job' in str(path) else found

        # Install the fake reader.
        with patch.object(audio_flags, 'stream_flags', lose):
            # Trim into MKV.
            destination, printed, failed = self.trimmed(clip, 'mkv')
        # The job must stop.
        self.assertTrue(failed)
        # No output.
        self.assertFalse(destination.exists())
        # The message names the flag that went missing.
        self.assertIn('Dolby Surround (Pro Logic)', printed)
        # And says nothing was changed.
        self.assertIn('Nothing was changed', printed)
        # No working files.
        self.assertEqual(leftovers(destination.parent), [])

    # Scenario: 8 s of FLAC with an Auro-3D marker (a special carrier tone plus faint noise, from auro_fixtures) trimmed
    # into MKV and MP4 with the track already marked as detected. Expects the job to succeed. A failure means lossless
    # sound no longer decodes identically or the Auro-3D check wrongly rejects a good file.
    def test_lossless_sound_decodes_the_same_and_auro_3d_is_still_detected(self):
        # 8 seconds at 48 kHz.
        frames = 48000 * 8
        # Five quiet dithered channels.
        quiet = [auro.dithered(frames, n, 30) for n in range(5)]
        # Raw 32-bit PCM file with the carrier on the first channel and the quiet ones after it.
        raw = self.folder / 'auro.raw'
        raw.write_bytes(auro.s32([auro.carrier(frames, 20, 1000), *quiet]))
        # Both containers that can hold FLAC.
        for extension in ('mkv', 'mp4'):
            # Wrap the raw PCM as FLAC with pictures.
            clip = with_picture(self.folder / f'auro.{extension}', '-f', 's32le', '-ar', '48000', '-channel_layout', '5.1',
                                '-i', raw, ['-c:a', 'flac'], seconds=8)
            # Report each separately.
            with self.subTest(extension):
                # auro_detected=[1] says stream 1 was found to be Auro-3D before the job.
                destination, printed, failed = self.trimmed(clip, extension, auro_detected=[1])
                # No failure.
                self.assertFalse(failed, printed[-2500:])
                # The file exists.
                self.assertTrue(destination.is_file())

    # Scenario: the track was Auro-3D, but the check on the new file (faked) finds nothing. Expects the job to stop with
    # a message and no file. A failure means a lost Auro-3D layer would go unnoticed.
    def test_an_auro_3d_track_that_no_longer_shows_is_a_stop(self):
        # 8 seconds at 48 kHz.
        frames = 48000 * 8
        # Same Auro-3D style raw sound as above, built inline.
        raw = self.folder / 'auro2.raw'
        raw.write_bytes(auro.s32([auro.carrier(frames, 20, 1000), *[auro.dithered(frames, n, 30) for n in range(5)]]))
        # Wrap as FLAC in an MKV.
        clip = with_picture(self.folder / 'auro2.mkv', '-f', 's32le', '-ar', '48000', '-channel_layout', '5.1', '-i', raw,
                            ['-c:a', 'flac'], seconds=8)
        # Make the worker's Auro-3D examination answer "not found" for every track.
        with patch.object(worker, 'examine_auro_tracks', lambda path, movie, tracks: {t['index']: ('not found', None)
                                                                                      for t in tracks}):
            # Trim with the track marked as detected earlier.
            destination, printed, failed = self.trimmed(clip, 'mkv', auro_detected=[1])
        # The job must stop.
        self.assertTrue(failed)
        # With the explanation.
        self.assertIn('was Auro-3D, and the new file no longer shows it', printed)
        # And no file.
        self.assertFalse(destination.exists())


# Edits DTS core bytes into the DTS-ES form: in every core frame header, sets bits in byte 10 so the extension
# (XCh, discrete 6.1) is flagged. SYNTHETIC: only the header bit changes, so it is a flag test, not a real ES recording.
# (The name starts audio_flags_ but this is a test helper in this file, not part of the audio_flags module.)
def audio_flags_es(core):
    # Mutable copy of the bytes and the search position.
    out, at = bytearray(core), 0
    # Walrus operator: find the next core sync word from position at; stop when none is found (-1).
    while (at := out.find(audio_flags.DTS_CORE_SYNC, at)) >= 0:
        # Keep the low four bits of byte 10 and set the high nibble to 1 (the extension flag in this fixture).
        out[at + 10] = (out[at + 10] & 0x0F) | 0x10
        # Move past the sync word so the same frame is not found again.
        at += 4
    # Back to immutable bytes.
    return bytes(out)


# Builds a DTS-HD-looking stream from core bytes: after each core frame, adds the DTS-HD substream sync word and 60 zero
# bytes. SYNTHETIC: it makes the flag appear, not a decodable HD stream.
def audio_flags_hd(core):
    # Offsets of every core frame start (sync word found at each index).
    starts = [i for i in range(len(core) - 3) if core[i:i + 4] == audio_flags.DTS_CORE_SYNC]
    # For each frame (start to next start, the last to the end), keep the frame and append the HD marker and padding.
    return b''.join(core[a:b] + audio_flags.DTS_HD_SYNC + bytes(60) for a, b in zip(starts, starts[1:] + [len(core)]))


# Writes extra bytes at the end of the first SOUND sample entry of an MP4 (or inside one named child box of it) and makes
# every box around them longer by the same amount, so the file stays valid. Inputs: path (the MP4), extra (bytes to
# insert), inside (optional 4-byte box type to insert into). The path's file is rewritten. Used to build SYNTHETIC
# Dolby Atmos and ambisonic labels that FFmpeg itself cannot make.
def grow_sound_entry(path, extra, inside=None):
    """Write extra bytes at the end of the first sound entry of an MP4 (inside a box of it when named), and make every box
    around them longer. The moov box must come after the media data, as FFmpeg writes it without fast start. SYNTHETIC."""
    # The whole file as bytes.
    data = path.read_bytes()
    # The first track box whose handler (hdlr) type is 'soun'. Offset +16 is past the 8-byte box header and the 4 bytes
    # of version and flags and 4 bytes of "predefined" in hdlr, where the 4-letter handler type sits.
    track = next(t for t in mp4_audio_boxes.find(data, [b'moov', b'trak'])
                 if mp4_audio_boxes.find(data, [b'mdia', b'hdlr'], t[0] + 8, t[0] + t[1])
                 and data[mp4_audio_boxes.find(data, [b'mdia', b'hdlr'], t[0] + 8, t[0] + t[1])[0][0] + 16:][:4] == b'soun')
    # Boxes whose size field must grow: moov first, then the track.
    parents = [(m[0], m[1]) for m in [mp4_audio_boxes.find(data, [b'moov'])[0], track]]
    # The path from the track down to the sample description box.
    chain = [b'mdia', b'minf', b'stbl', b'stsd']
    # Search window: the inside of the track box (skip its 8-byte header).
    start, end = track[0] + 8, track[0] + track[1]
    # Walk down the chain one level at a time.
    for kind in chain:
        # The first child of that type inside the current window.
        box = mp4_audio_boxes.find(data, [kind], start, end)[0]
        # It also needs a bigger size afterwards.
        parents.append(box)
        # Narrow the window to this box's contents.
        start, end = box[0] + 8, box[0] + box[1]
    # The first sample entry sits 16 bytes into stsd (8 header, 4 version and flags, 4 entry count).
    entry_at = parents[-1][0] + 16
    # Its stored size is a big-endian 32-bit number.
    entry_size = struct.unpack('>I', data[entry_at:entry_at + 4])[0]
    # The entry's size must grow too.
    parents.append((entry_at, entry_size))
    # When a child box of the entry is named (for example dec3), grow that one instead of the entry itself.
    if inside:
        # Child boxes of an audio sample entry start after its 8-byte header and 28 bytes of fixed audio fields.
        box = next(b for b in mp4_audio_boxes.boxes(data, entry_at + 8 + 28, entry_at + entry_size) if b[2] == inside)
        # That child's size must grow as well.
        parents.append((box[0], box[1]))
    # Mutable copy to edit.
    out = bytearray(data)
    # Insert just after the last (innermost) box's current end.
    insert = parents[-1][0] + parents[-1][1]
    # Slice assignment of an empty slice inserts the bytes.
    out[insert:insert] = extra
    # Update every enclosing box's 4-byte size field in place.
    for at, size in parents:
        # pack_into writes the new big-endian size at its offset.
        struct.pack_into('>I', out, at, size + len(extra))
    # Save the edited file over the original path.
    path.write_bytes(bytes(out))
    # Give the path back.
    return path


# Class: protects the checks on MP4 sound boxes (Dolby Atmos label, ambisonic marking) and the box reader itself.
# These labels live in boxes that FFmpeg drops when it re-writes a file, so the app must refuse the trim or say it
# is not copied. The labels are SYNTHETIC (added by hand), so these tests prove the app's reaction, not real recordings.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class SoundBoxTests(unittest.TestCase):
    # Runs once: makes the scratch folder.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)

    # Helper: trims 1.5 s to 4 s of the clip into the given container. Returns (output path, printed text, failed).
    def trimmed(self, clip, extension):
        # The output name is built from the source's stem so cases do not collide.
        destination = self.folder / f'{clip.stem}-out.{extension}'
        # Run the job with the trim.
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.5', 'end': '4'}))
        # Hand all three back.
        return destination, printed, failed

    # Scenario: an E-AC-3 track in an MP4 with a hand-added Dolby Atmos label. Expects a trim into MP4 or MOV to be
    # refused (FFmpeg would drop the label) and a trim into MKV to work. A failure means the Atmos label is lost
    # silently, or MKV is refused for no reason.
    def test_a_dolby_atmos_label_in_an_mp4_is_refused_for_mp4_and_mov_and_kept_for_mkv(self):
        # SYNTHETIC: FFmpeg cannot make Dolby Atmos (JOC) sound, so two bytes are added to the dec3 box of an ordinary
        # E-AC-3 track by hand. Measured: FFmpeg writes dec3 again from the stream and does not keep them.
        audio = encode_audio(self.folder / 'a.eac3', 'eac3', '5.1')
        # Wrap the audio in an MP4, then append the two bytes [1, 16] inside its dec3 box.
        clip = grow_sound_entry(with_picture(self.folder / 'joc.mp4', '-i', audio, ['-c:a', 'copy']), bytes([1, 16]), b'dec3')
        # Prove the fixture: the reader sees the label (flag True, value 16).
        self.assertEqual(mp4_audio_boxes.audio_entries(clip)[0]['dec3'], (True, 16))
        # The two containers that would drop the label.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension):
                # Try the trim.
                destination, printed, failed = self.trimmed(clip, extension)
                # It must be refused.
                self.assertTrue(failed)
                # The reason names the label.
                self.assertIn('labelled Dolby Atmos', printed)
                # And nothing is written.
                self.assertFalse(destination.exists())
        # MKV keeps the sound as it is, so the trim works.
        destination, printed, failed = self.trimmed(clip, 'mkv')
        # No failure.
        self.assertFalse(failed, printed[-2000:])
        # The file exists.
        self.assertTrue(destination.is_file())

    # Scenario: a four-channel AAC track in an MP4 with a hand-added ambisonic (SA3D) box. Expects any trim, even into
    # MKV, to be refused before anything is written. A failure means the ambisonic marking could be lost or a
    # half-written file left behind.
    def test_ambisonic_marking_in_an_mp4_refuses_the_trim_before_anything_is_written(self):
        # SYNTHETIC: a four-channel AAC track with an SA3D box added by hand. Measured: FFmpeg drops the box.
        base = self.folder / 'four.mp4'
        # Make a 4 s clip whose one sound channel is copied into four channels, encoded as AAC.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=4', '-f', 'lavfi', '-i',
                  'anoisesrc=r=48000:d=4', '-af', 'pan=4c|c0=c0|c1=c0|c2=c0|c3=c0', '-c:v', 'libx264', '-g', '30', '-c:a',
                  'aac', '-b:a', '256k', base)
        # SA3D payload: version 0, type 0, first-order (1), channel order 0, normalisation 0, 4 channels, then the channel map 0,1,2,3.
        order = struct.pack('>BBIBBI', 0, 0, 1, 0, 0, 4) + struct.pack('>4I', 0, 1, 2, 3)
        # Wrap the payload in a box (size, then the type 'SA3D') and append it to the sound entry.
        clip = grow_sound_entry(base, struct.pack('>I4s', 8 + len(order), b'SA3D') + order)
        # Prove the fixture: the reader finds the marking.
        self.assertIsNotNone(mp4_audio_boxes.audio_entries(clip)[0]['sa3d'])
        # Both an MP4 output and an MKV output must be refused.
        for extension in ('mp4', 'mkv'):
            # Report each separately.
            with self.subTest(extension):
                # Try the trim.
                destination, printed, failed = self.trimmed(clip, extension)
                # Refused.
                self.assertTrue(failed)
                # With the reason.
                self.assertIn('marked as ambisonic sound', printed)
                # No output.
                self.assertFalse(destination.exists())
                # No working files in the folder.
                self.assertEqual(leftovers(self.folder), [])

    # Scenario: the same ambisonic clip, but a plain remux with no trim. Expects success, a message that FFmpeg does not
    # copy the marking, and no SA3D in the result. A failure means the user is not told the marking was dropped.
    def test_a_plain_remux_says_that_the_ambisonic_marking_is_not_copied(self):
        # Build the same four-channel clip, 3 s long.
        base = self.folder / 'four2.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=3', '-f', 'lavfi', '-i',
                  'anoisesrc=r=48000:d=3', '-af', 'pan=4c|c0=c0|c1=c0|c2=c0|c3=c0', '-c:v', 'libx264', '-g', '30', '-c:a',
                  'aac', '-b:a', '256k', base)
        # SA3D payload as in the previous test.
        order = struct.pack('>BBIBBI', 0, 0, 1, 0, 0, 4) + struct.pack('>4I', 0, 1, 2, 3)
        # Append the SA3D box.
        clip = grow_sound_entry(base, struct.pack('>I4s', 8 + len(order), b'SA3D') + order)
        # Output for the plain remux.
        destination = self.folder / 'plain-out.mp4'
        # No trim key, so this is an ordinary remux.
        printed, failed = run_job(remux_job(clip, destination))
        # It succeeds.
        self.assertFalse(failed, printed[-1500:])
        # The user is told the marking is not carried.
        self.assertIn('FFmpeg does not copy that marking', printed)
        # And the result really has no SA3D.
        self.assertIsNone(mp4_audio_boxes.audio_entries(destination)[0]['sa3d'])

    # Scenario: an ordinary AAC MP4, a file that does not exist, and the problems list for an unmarked track. Expects
    # codec mp4a with no dec3 and no SA3D, None for the missing file, and no problems. A failure means the reader
    # invents labels, or raises instead of saying nothing for unreadable files.
    def test_the_box_reader_reads_plain_files_and_says_nothing_it_cannot_read(self):
        # A plain AAC clip.
        clip = with_picture(self.folder / 'plain.mp4', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:d=5', ['-c:a', 'aac'])
        # First sound entry as the reader sees it.
        entry = mp4_audio_boxes.audio_entries(clip)[0]
        # AAC has the code mp4a and carries neither label.
        self.assertEqual((entry['codec'], entry['dec3'], entry['sa3d']), ('mp4a', None, None))
        # A missing file gives None rather than an error.
        self.assertIsNone(mp4_audio_boxes.audio_entries(self.folder / 'missing.mp4'))
        # Comparing with an unreadable "before" (None) reports nothing.
        self.assertEqual(mp4_audio_boxes.problems(None, [entry]), [])


# Class: package T4. It protects the correction of a cut FLAC track's header (STREAMINFO): after a cut the track must
# state its new length and no old checksum, otherwise players show a wrong duration or report a bad checksum (#324).
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class FlacLengthTests(unittest.TestCase):
    """Package T4: a cut FLAC track states its own length and no checksum (#324)."""

    # Runs once: makes a 4 s FLAC clip in MKV and in MP4.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # NOTE: this changes the shared fixture table media.SOUND for every other test in the same process (setdefault
        # adds the key only if missing, and nothing removes it). It is harmless today but is shared global state.
        media.SOUND.setdefault('flac', ('-c:a', 'flac'))
        # One clip per container, with FLAC sound.
        cls.clips = {extension: media.make_clip(cls.folder / f'f.{extension}', media.H264, 0, codec='flac')
                     for extension in ('mkv', 'mp4')}

    # Helper: reads a track's STREAMINFO and returns (stated total samples, the 16-byte checksum field).
    def stated(self, path):
        # Stream 1 is the sound track in these clips.
        info = flac_streaminfo.streaminfo(media.FFMPEG, path, 1)
        # Bytes 18 to 33 of the 34-byte STREAMINFO hold the MD5 of the unencoded audio.
        return flac_streaminfo.total_samples(info), info[18:34]

    # Scenario: cut 1 s to 3 s of each FLAC clip through the join path. Expects the stated length to equal the real
    # decoded sample count, to be shorter than the original 4 s, the checksum to be all zeros (meaning "not stated"),
    # the message "its stated length is now", and a clean decode. A failure means players see a wrong length or a bad checksum.
    def test_a_cut_flac_track_states_its_own_length_and_no_checksum_in_each_container(self):
        # The source states 4 s at 48000 samples a second.
        self.assertEqual(self.stated(self.clips['mkv'])[0], 4 * 48000)
        # And it has a real checksum (at least one non-zero byte).
        self.assertTrue(any(self.stated(self.clips['mkv'])[1]))
        # Both containers.
        for extension, clip in self.clips.items():
            # Report each separately.
            with self.subTest(extension):
                # Output of the cut.
                out = self.folder / f'cut.{extension}'
                # Run the one-clip join with a 1 s to 3 s trim.
                _, printed = quietly(worker.run_join_job, {'sources': [str(clip)], 'destination': str(out),
                                                           'trims': [{'start': '1', 'end': '3'}]})
                # Read what the cut file states.
                total, md5 = self.stated(out)
                # Count the samples that really decode (one channel, as the fixture's header counts per channel).
                counted = flac_streaminfo.counted_samples(media.FFMPEG, out, 1, 1)
                # The stated length must be true.
                self.assertEqual(total, counted)
                # And shorter than the whole source.
                self.assertLess(total, 4 * 48000)
                # The old checksum no longer applies, so it must be 16 zero bytes.
                self.assertEqual(md5, bytes(16))
                # The user is told the length was corrected.
                self.assertIn('its stated length is now', printed.getvalue())
                # FFmpeg can decode the whole file without error (output to the null muxer).
                media.run(media.FFMPEG, '-v', 'error', '-i', out, '-f', 'null', '-')

    # Scenario: a trimmed remux of the FLAC MKV, then the correction run on the untouched source. Expects the trimmed
    # file's length and checksum to be right, and the source to need no correction (empty list) and keep its length.
    # A failure means the remux step undoes the correction, or whole files are rewritten needlessly.
    def test_a_trimmed_remux_keeps_the_corrected_length_and_a_whole_file_is_left_alone(self):
        # Fresh folder for this job.
        folder = self.folder / 'job'
        folder.mkdir()
        # Remux with a 1 s to 3 s trim.
        printed, failed = run_job(remux_job(self.clips['mkv'], folder / 'out_trimmed.mkv', trim={'start': '1', 'end': '3'}))
        # No failure.
        self.assertFalse(failed, printed[-2000:])
        # Read the result's stated length and checksum.
        total, md5 = self.stated(folder / 'out_trimmed.mkv')
        # The stated length equals the decoded count.
        self.assertEqual(total, flac_streaminfo.counted_samples(media.FFMPEG, folder / 'out_trimmed.mkv', 1, 1))
        # And no checksum is stated.
        self.assertEqual(md5, bytes(16))
        # The same source remuxed whole, with no trim at all.
        whole = folder / 'whole.mkv'
        # Run the remux without a trim.
        printed, failed = run_job(remux_job(self.clips['mkv'], whole))
        # It finished.
        self.assertFalse(failed, printed[-2000:])
        # Running the correction on the uncut source finds nothing to change.
        self.assertEqual(flac_streaminfo.correct(media.FFMPEG, media.shutil.which('ffprobe'), self.clips['mkv']), [])
        # The source still states its whole length.
        self.assertEqual(self.stated(self.clips['mkv'])[0], 4 * 48000)
        # The whole-file remux was made, states its whole length and needs no correction either.
        self.assertTrue(whole.exists())
        # Its stated length is the whole 4 seconds.
        self.assertEqual(self.stated(whole)[0], 4 * 48000)
        # Nothing to correct in it.
        self.assertEqual(flac_streaminfo.correct(media.FFMPEG, media.shutil.which('ffprobe'), whole), [])


# Class: package T3. It protects the promise that an MKV's attached files (fonts, notes) come through a trim into an
# MKV byte for byte, that other containers are refused clearly, and that every proof step (stopped on a difference,
# set-aside copy, ffprobe use) behaves as designed.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class AttachedFilesTests(unittest.TestCase):
    """Package T3: the attached files of an MKV are kept, byte for byte, through a trim into an MKV."""

    # Runs once: makes an MKV carrying two attachments (a font and a text file).
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # A plain clip to attach files to.
        base = media.make_clip(cls.folder / 'base.mkv', media.H264, 0)
        # (path, MIME type) of each attachment, filled below.
        cls.fonts = []
        # Two attachments of different sizes and types.
        for number, (name, mime) in enumerate((('One.ttf', 'font/ttf'), ('notes.txt', 'text/plain'))):
            # Where the attachment's content is written.
            path = cls.folder / name
            # 256 distinct byte values repeated 3 or 4 times, plus the name: content that is easy to tell apart.
            path.write_bytes(bytes(range(256)) * (3 + number) + name.encode())
            # Remember it with its MIME type.
            cls.fonts.append((path, mime))
        # Copy every stream of the base clip.
        command = [media.FFMPEG, '-v', 'error', '-y', '-i', base, '-map', '0', '-c', 'copy']
        # Add each attachment with its MIME type.
        for number, (path, mime) in enumerate(cls.fonts):
            # -attach adds the file; the metadata key mimetype is required by Matroska for attachments.
            command += ['-attach', path, f'-metadata:s:t:{number}', f'mimetype={mime}']
        # The finished clip with attachments.
        cls.clip = cls.folder / 'attached.mkv'
        # Run FFmpeg.
        media.run(*command, cls.clip)

    # Scenario: trim the attached MKV into a new MKV. Expects the same two attachments (name, type, size, id) with
    # the same content (digest), no working files and a 2 s result. A failure means fonts or other attachments could
    # be lost or changed by a trim, which can break subtitle display.
    def test_the_attached_files_are_in_the_new_file_exactly_as_they_were(self):
        # Path of mkvmerge, used to list attachments.
        tool = worker.mkv_tool_path('mkvmerge')
        # Attachments of the source.
        before = trim_attachments.listed(tool, self.clip)
        # The fixture has two.
        self.assertEqual(len(before), 2)
        # Planned output.
        destination = self.folder / 'out_trimmed.mkv'
        # Run the trim job.
        printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        # No failure.
        self.assertFalse(failed, printed[-2500:])
        # Attachments of the result.
        after = trim_attachments.listed(tool, destination)
        # Same name, type, size and unique id, in the same order.
        self.assertEqual([(a['name'], a['type'], a['size'], a['uid']) for a in after],
                         [(b['name'], b['type'], b['size'], b['uid']) for b in before])
        # A folder to extract the result's attachments into.
        scratch = self.folder / 'extracted'
        scratch.mkdir()
        # Extract them with mkvextract.
        paths = trim_attachments.extract(worker.mkv_tool_path('mkvextract'), destination, scratch, after)
        # Compare each extracted file's digest with the original file's.
        for item, (original, _) in zip(after, self.fonts):
            # Equal digests mean byte-identical content.
            self.assertEqual(trim_attachments.digest(paths[item['id']]), trim_attachments.digest(original))
        # No working files left in the shared folder.
        self.assertEqual(leftovers(self.folder), [])
        # The trimmed section is about 2 s.
        self.assertAlmostEqual(duration(destination), 2.0, delta=0.1)

    # Scenario: the same trim but into MP4. Expects a refusal saying attachments can only be kept from MKV into MKV,
    # with nothing written. A failure means attachments would be dropped silently on the way to another container.
    def test_attached_files_cannot_be_carried_into_another_container_yet_and_nothing_is_written(self):
        # Output as MP4.
        destination = self.folder / 'out_trimmed.mp4'
        # Run the trim job.
        printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        # Refused.
        self.assertTrue(failed)
        # With the reason.
        self.assertIn('can keep them only from an MKV into an MKV', printed)
        # No output.
        self.assertFalse(destination.exists())
        # No working files.
        self.assertEqual(leftovers(self.folder), [])

    # Scenario: make the content check of extracted attachments disagree (append 'x' to the digest of files in an
    # 'after' folder). Expects the job to fail with "not exactly the original" and write nothing. A failure means a
    # changed attachment would be accepted.
    def test_a_difference_in_an_attached_file_stops_the_job(self):
        # Output that must not appear.
        destination = self.folder / 'changed_trimmed.mkv'
        # Keep the real digest function.
        real = trim_attachments.digest
        # Replace it with one that alters the digest for paths containing 'after' (the extracted copies of the result).
        with patch.object(trim_attachments, 'digest', lambda path: real(path) + ('x' if 'after' in str(path) else '')):
            # Run the trim job under the fault.
            printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        # The job failed.
        self.assertTrue(failed)
        # With the matching message.
        self.assertIn('not exactly the original', printed)
        # No output.
        self.assertFalse(destination.exists())

    # Scenario: the set-aside copy (the clip without attachments, which is what gets cut) is replaced by a different
    # file. Expects the job to stop before any cut, with advice that does not point to Joining (which refuses
    # attachments). A failure means the cut could proceed on a copy that is not the user's file.
    def test_a_set_aside_copy_that_differs_from_the_original_stops_the_job_before_any_cut(self):
        # A clip with different pictures (number 0.5 changes the content).
        other = media.make_clip(self.folder / 'other.mkv', media.H264, 0.5)
        # Output that must not appear.
        destination = self.folder / 'proof_trimmed.mkv'

        # Fake for trim_attachments.strip: instead of removing attachments it writes the unrelated clip.
        def different(mkvmerge, source, copy):
            # A file whose packets are not the original's
            Path(copy).write_bytes(other.read_bytes())      # a file whose packets are not the original's

        # Install the fake.
        with patch.object(trim_attachments, 'strip', different):
            # Run the trim job.
            printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        # The job failed.
        self.assertTrue(failed)
        # The message says the copy could not be proven against the original.
        self.assertIn('could not be proven against your original', printed)
        # Joining refuses attached files, so it is no advice
        self.assertNotIn('with Joining', printed)          # Joining refuses attached files, so it is no advice
        # The advice offered is to trim the copy.
        self.assertIn('trim the copy', printed)
        # No output.
        self.assertFalse(destination.exists())
        # No working files.
        self.assertEqual(leftovers(self.folder), [])

    # Scenario: make the real set-aside copy and compare it with the original, then with a different clip. Expects a
    # match for the copy and a mismatch for the other clip. A failure means the proof either accepts anything or
    # rejects its own copy.
    def test_the_real_set_aside_copy_holds_the_originals_packets(self):
        # Where the copy goes.
        copy = self.folder / 'aside.mkv'
        # Make it for real (mkvmerge without attachments).
        trim_attachments.strip(worker.mkv_tool_path('mkvmerge'), self.clip, copy)
        # Path of ffprobe.
        ffprobe = media.shutil.which('ffprobe')
        # Same packets as the original.
        self.assertTrue(trim_attachments.same_packets(ffprobe, self.clip, copy))
        # A different clip for contrast.
        other = media.make_clip(self.folder / 'other2.mkv', media.H264, 0.5)
        # Different packets must not match.
        self.assertFalse(trim_attachments.same_packets(ffprobe, self.clip, other))

    # Scenario: the disk-room check (faked to fail) happens before the set-aside copy step. Expects the job to fail and
    # the copy function never to be called. A failure means a job could fill a full disk with a copy.
    def test_room_is_checked_before_the_set_aside_copy_is_made(self):
        # Records any call made to the fake copy function.
        calls = []
        # Fake strip that only records; fake require_room that always raises "no room". The continuation line needs a comment above.
        with patch.object(trim_attachments, 'strip', lambda *a: calls.append(a)), \
                patch.object(worker, 'require_room', side_effect=worker.NoRoom('no room here')):
            # Run the trim job.
            printed, failed = run_job(remux_job(self.clip, self.folder / 'room_trimmed.mkv',
                                                trim={'start': '1', 'end': '3'}))
        # The job failed.
        self.assertTrue(failed)
        # The copy step was never reached.
        self.assertEqual(calls, [])

    # Scenario: count the ffprobe processes started to compare two files, and check progress lines, the codec setup
    # bytes and the duration tolerance. Expects two ffprobe runs (one per file), at least one "packets compared"
    # progress sentence, a mismatch when the setup hashes differ, and a 1 ms (but not 10 ms) duration difference
    # accepted. A failure means the proof is slower than designed or misses setup-byte or timing differences.
    def test_each_file_is_read_by_one_ffprobe_with_progress_and_the_setup_bytes_and_durations_are_compared(self):
        # Make the copy.
        copy = self.folder / 'aside2.mkv'
        trim_attachments.strip(worker.mkv_tool_path('mkvmerge'), self.clip, copy)
        # Path of ffprobe.
        ffprobe = media.shutil.which('ffprobe')
        # Commands of packet-reading ffprobe processes, and progress sentences heard.
        started, said = [], []
        # The real Popen.
        real = subprocess.Popen

        # Wrapper that notes ffprobe packet reads and then really starts the process.
        def counting(command, *a, **k):
            # Only the packet-listing runs count (their arguments contain 'packet=').
            if any('packet=' in str(part) for part in command):
                # Note it.
                started.append(command)
            # Start the process as normal.
            return real(command, *a, **k)

        # SAY_EVERY=0 makes progress sentences appear immediately; the continuation line needs the comment above.
        with patch.object(trim_attachments.subprocess, 'Popen', counting), \
                patch.object(trim_attachments, 'SAY_EVERY', 0):
            # Compare; progress sentences are collected in said.
            self.assertTrue(trim_attachments.same_packets(ffprobe, self.clip, copy, say=said.append))
        # one for each file, not one for each track
        self.assertEqual(len(started), 2)                 # one for each file, not one for each track
        # Some progress was reported, and it says how many packets were compared.
        self.assertTrue(said and 'packets compared' in said[0])
        # The codec's setup bytes are part of the proof.
        # Fake the per-track setup hashes so the two files disagree.
        with patch.object(trim_attachments, 'track_facts', side_effect=[{0: 'SHA256:a'}, {0: 'SHA256:b'}]):
            # Different setup bytes must fail the comparison.
            self.assertFalse(trim_attachments.same_packets(ffprobe, self.clip, copy))
        # So are durations, within one millisecond tick.
        # A packet as text fields: pts, dts, duration, size, flags, data hash.
        one = ['0.000000', '0.000000', '0.040000', '100', 'K__', 'SHA256:x']
        # A duration 1 ms longer is within the tick, so the packets still match.
        self.assertTrue(trim_attachments.same_packet(one, one[:2] + ['0.041000'] + one[3:]))
        # 10 ms longer is a real difference.
        self.assertFalse(trim_attachments.same_packet(one, one[:2] + ['0.050000'] + one[3:]))

    # Scenario: ffprobe on a missing file, then a Stop (Cancelled) raised mid-comparison. Expects RuntimeError for the
    # missing file, and after Stop both ffprobe processes to have ended. A failure means a failed read goes unreported
    # or a Stop leaves ffprobe processes running.
    def test_a_failed_ffprobe_is_an_error_and_stop_ends_both_ffprobe_processes(self):
        # Path of ffprobe.
        ffprobe = media.shutil.which('ffprobe')
        # list() drives the generator to its end so the exit status check runs.
        with self.assertRaises(RuntimeError):
            # A missing file makes ffprobe fail.
            list(trim_attachments.packet_lines(ffprobe, self.folder / 'missing.mkv', []))
        # Make a real copy for the second half.
        copy = self.folder / 'aside3.mkv'
        trim_attachments.strip(worker.mkv_tool_path('mkvmerge'), self.clip, copy)
        # The ffprobe processes started.
        seen = []
        # The real Popen.
        real = subprocess.Popen

        # Wrapper that starts the process and remembers it when it is a packet read.
        def recording(command, *a, **k):
            # Start for real.
            process = real(command, *a, **k)
            # Only the packet-listing runs are remembered.
            if any('packet=' in str(part) for part in command):
                # Keep the process object so its state can be checked later.
                seen.append(process)
            # Hand it back.
            return process

        # Fake comparison that behaves like a Stop request arriving.
        def stop(*_):
            # Cancelled is the worker's Stop exception.
            raise worker.job_control.Cancelled()

        # Record processes and make the first packet comparison raise Cancelled. The continuation line needs the comment above.
        with patch.object(trim_attachments.subprocess, 'Popen', recording), \
                patch.object(trim_attachments, 'same_packet', stop):
            # The Stop must propagate out.
            with self.assertRaises(worker.job_control.Cancelled):
                # Start the comparison.
                trim_attachments.same_packets(ffprobe, self.clip, copy)
        # Two processes were started (one per file).
        self.assertEqual(len(seen), 2)
        # poll() returns None while a process is running; every process must have ended.
        self.assertTrue(all(process.poll() is not None for process in seen))


# Builds one PGS subtitle segment (the .sup file format of Blu-ray picture subtitles): the letters 'PG', a 4-byte time
# in 90 kHz ticks, 4 zero bytes (decode time, unused here), a 1-byte segment kind, a 2-byte body length, then the body.
# SYNTHETIC: used only to make test subtitles.
def sup_segment(pts, kind, body):
    # int(pts * 90000) turns seconds into ticks; to_bytes(4, 'big') writes it as 4 big-endian bytes.
    return b'PG' + int(pts * 90000).to_bytes(4, 'big') + bytes(4) + bytes([kind]) + len(body).to_bytes(2, 'big') + body


# Builds one display set: the group of segments that changes what is on screen. Inputs: pts (seconds), state (0x80 starts
# a new "epoch" a decoder can begin from, 0x00 is a normal update), draw (True draws a tiny picture, False clears the
# screen), number (composition number). Returns the bytes. SYNTHETIC.
def sup_set(pts, state, draw, number):
    """One display set of a .sup stream that draws a tiny picture (draw) or clears the screen. SYNTHETIC."""
    # Object reference (id, window, flags, x, y) for the picture; nothing when only clearing.
    objects = struct.pack('>HBBHH', 0, 0, 0, 8, 8) if draw else b''
    # 0x16 is the presentation composition segment: screen size 64x32, frame rate code, number, state, no palette update, palette 0, object count.
    out = sup_segment(pts, 0x16, struct.pack('>HHBHBBBB', 64, 32, 0x10, number, state, 0, 0, 1 if draw else 0) + objects)
    # 0x17 is the window definition: one window with its position (8, 8) and size 4 x 2.
    out += sup_segment(pts, 0x17, bytes([1, 0]) + struct.pack('>HHHH', 8, 8, 4, 2))
    # Only a drawing set carries palette and picture data.
    if draw:
        # 0x14 is the palette: entry 0 transparent, entry 1 white and opaque (Y, Cr, Cb, alpha values).
        out += sup_segment(pts, 0x14, bytes([0, 0, 0, 16, 128, 128, 0, 1, 235, 128, 128, 255]))
        # Hand-built run-length-coded picture data, the same five bytes repeated for each of the two lines (SYNTHETIC; palette colour 1).
        rle = bytes([0, 0x84, 1, 0, 0]) * 2
        # 0x15 is the object (picture) segment: id, version, "first and last fragment" flag, data length, width 4, height 2, then the coded data.
        out += sup_segment(pts, 0x15, struct.pack('>HBB', 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3, 'big')
                           + struct.pack('>HH', 4, 2) + rle)
    # 0x80 is the end-of-set segment.
    return out + sup_segment(pts, 0x80, b'')


# (time, state, draws): epoch start 0x80, normal case 0x00. SYNTHETIC picture subtitles, never from a real disc.
PGS_SETS = [(0.3, 0x80, True), (0.8, 0x00, False), (1.5, 0x00, False), (2.5, 0x80, True), (3.2, 0x00, True), (3.8, 0x00, False),
            (4.5, 0x00, True), (5.3, 0x00, False)]


# Class: package T6. It protects cutting PGS picture subtitles by their display sets: the cut must start at a set a
# decoder can begin from, drop clearing sets before it, refuse a cut across a picture that is on screen, and refuse
# a start that depends on an earlier set. Wrong handling would give subtitles that never show or that stay on screen.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class PictureSubtitleTests(unittest.TestCase):
    """Package T6: PGS pictures are cut by their display sets, from one MKV into an MKV."""

    # Runs once: builds a .sup file from PGS_SETS and muxes it with a 6 s clip into an MKV.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # The subtitle file.
        sup = cls.folder / 'subs.sup'
        # Concatenate one display set per entry of PGS_SETS, numbered from 0.
        sup.write_bytes(b''.join(sup_set(at, state, draw, n) for n, (at, state, draw) in enumerate(PGS_SETS)))
        # A 6 s picture clip long enough for all sets.
        base = media.make_clip(cls.folder / 'base.mkv', media.H264, 0, seconds=6)
        # The combined test file.
        cls.clip = cls.folder / 'pgs.mkv'
        # mkvmerge writes picture, sound and the subtitle track into one MKV.
        media.run(worker.mkv_tool_path('mkvmerge'), '-o', cls.clip, base, sup)

    # Helper: runs a trim from start to end seconds into the given container. Returns (output path, printed text, failed).
    def cut(self, start, end, extension='mkv'):
        # A name unique to this cut.
        destination = self.folder / f'cut-{start}-{end}.{extension}'
        # Run the job.
        printed, failed = run_job(remux_job(self.clip, destination, trim={'start': start, 'end': end}))
        # Hand all three back.
        return destination, printed, failed

    # Helper: reads the PGS display sets of the first subtitle stream of a file.
    def sets_of(self, path):
        # Probe the file for its streams.
        movie = worker.probe(path)
        # The index of the first subtitle stream.
        index = next(s['index'] for s in movie['streams'] if s['codec_type'] == 'subtitle')
        # Parse the sets with the pgs_sets module.
        return pgs_sets.display_sets(media.FFMPEG, path, index)

    # Scenario: read the fixture back. Expects the same times, states and draw flags that PGS_SETS wrote. A failure
    # means the fixture or the reader is wrong, so every other test in the class would be meaningless.
    def test_the_fixture_is_read_as_the_display_sets_that_were_written(self):
        # Sets as the reader sees them.
        sets = self.sets_of(self.clip)
        # Compare (time, state, has-picture) triples with the list that made the file.
        self.assertEqual([(float(s['pts']), s['state'], bool(s['objects'])) for s in sets],
                         [(a, b, c) for a, b, c in PGS_SETS])

    # Scenario: cut 1 s to 4 s. Expects the clearing set at 1.5 to be dropped and the epoch start at 2.5 to become the
    # first set (at 1.5 s in the new file), followed by the sets at 3.2 and 3.8 (shifted to 2.2 and 2.8). A failure means
    # the cut keeps sets a decoder cannot start from, or loses the ones it needs.
    def test_a_cut_keeps_the_sets_from_one_a_decoder_can_start_from_and_clears_before_it_are_dropped(self):
        # Cut and check success.
        destination, printed, failed = self.cut('1', '4')
        self.assertFalse(failed, printed[-2500:])
        # Read the sets of the result.
        sets = self.sets_of(destination)
        # The clearing set at 1.5 is dropped; the epoch start at 2.5 begins the track, one second and a half in.
        self.assertEqual([(round(float(s['pts']), 1), s['state'], bool(s['objects'])) for s in sets],
                         [(1.5, 0x80, True), (2.2, 0x00, True), (2.8, 0x00, False)])

    # Scenario: cut 3 s to 5 s (a picture is already on screen at the start) and 1 s to 3.5 s (a picture is on screen at
    # the end). Expects both to be refused with "A subtitle is on screen across the cut" and no file. A failure means a
    # cut could slice through a visible subtitle.
    def test_a_picture_on_screen_at_the_start_or_the_end_refuses_the_cut_and_writes_nothing(self):
        # The two refused ranges.
        for start, end in (('3', '5'), ('1', '3.5')):
            # Report each separately.
            with self.subTest(start=start, end=end):
                # Try the cut.
                destination, printed, failed = self.cut(start, end)
                # Refused.
                self.assertTrue(failed)
                # With the reason.
                self.assertIn('A subtitle is on screen across the cut', printed)
                # No output.
                self.assertFalse(destination.exists())

    # Scenario: cut 4 s to 5.5 s, where the first set after the start (at 4.5) is a normal update that needs the set
    # before it. Expects a refusal saying it depends on the one before it. A failure means a cut could begin with a
    # subtitle that a decoder cannot draw.
    def test_a_start_that_would_begin_on_a_set_that_depends_on_the_one_before_is_refused(self):
        # Try the cut.
        destination, printed, failed = self.cut('4', '5.5')
        # Refused.
        self.assertTrue(failed)
        # With the reason.
        self.assertIn('depends on the one before it', printed)
        # No output.
        self.assertFalse(destination.exists())

    # Scenario: the same file cut into MP4. Expects a refusal and no file (picture subtitles can be cut only from MKV
    # into MKV), and the printed text gives the reason. Only the MP4 output case is covered here.
    def test_other_picture_subtitles_and_mp4_output_are_still_refused_with_the_reason(self):
        # Try the cut into MP4.
        destination, printed, failed = self.cut('1', '4', 'mp4')
        # Refused.
        self.assertTrue(failed)
        # The reason is stated in plain words: picture subtitles can be cut only from one MKV into an MKV.
        self.assertIn('Only PGS pictures can be cut, from one MKV into an MKV.', printed)
        # No output.
        self.assertFalse(destination.exists())


# Class: protects the chapter retiming rules (remux_trim.retime_chapter_document): when a section is cut out, chapters
# move onto the section's timeline, the chapter in force at the cut start becomes the first, later ones go, and ends
# are clamped. Pure data tests; no media files are needed.
class RetimeChapterTests(unittest.TestCase):
    # Helper: builds a chapter document in the shape mkvextract writes: one edition with chapters One 0-10 s, Two 10-20 s
    # (with a child Two-a 12-15 s), Three 20-30 s and Four 30-40 s. Times are in nanoseconds.
    def document(self):
        # Inner helper: one chapter dictionary from start and end seconds, a name, and optional child chapters.
        def chapter(start, end, name, children=()):
            # 10 ** 9 turns seconds into nanoseconds.
            return {'start': start * 10 ** 9, 'end': end * 10 ** 9, 'names': [{'text': name}], 'children': list(children)}

        # The document with its single edition; the list wraps over lines inside brackets.
        return {'editions': [{'chapters': [chapter(0, 10, 'One'), chapter(10, 20, 'Two', [chapter(12, 15, 'Two-a')]),
                                           chapter(20, 30, 'Three'), chapter(30, 40, 'Four')]}]}

    # Helper: (start in whole seconds, name) of each top-level chapter, for easy comparison.
    def names(self, document):
        # Integer division by 10 ** 9 turns nanoseconds into seconds.
        return [(c['start'] // 10 ** 9, c['names'][0]['text']) for c in document['editions'][0]['chapters']]

    # Scenario: cut 14 s to 32 s. Expects Two (in force at 14 s) to become the first chapter at 0, Three at 6 s and Four at
    # 16 s, ends clamped to the section (6 s and 18 s), and the child Two-a to start at 0 and end at 1 s. A failure
    # means the chapter list in a trimmed file is wrong or has negative or overlong times.
    def test_chapters_move_to_the_section_and_the_one_in_force_begins_at_zero(self):
        # Retime with exact fractions of a second for the start and end of the section.
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(14), Fraction(32))
        # The three surviving chapters and their new starts.
        self.assertEqual(self.names(moved), [(0, 'Two'), (6, 'Three'), (16, 'Four')])
        # Two ends where Three begins: 20 - 14 = 6 s.
        self.assertEqual(moved['editions'][0]['chapters'][0]['end'], 6 * 10 ** 9)
        # Four's original end (40 s) is clamped to the section end: 32 - 14 = 18 s.
        self.assertEqual(moved['editions'][0]['chapters'][2]['end'], 18 * 10 ** 9)
        # Two-a (12 to 15) is still on screen at 14, so it begins at zero inside its parent and ends a second later.
        child = moved['editions'][0]['chapters'][0]['children'][0]
        # 15 - 14 = 1 s.
        self.assertEqual((child['start'], child['end']), (0, 1 * 10 ** 9))

    # Scenario: cut 20 s to 25 s. Expects only Three (it begins exactly at the start) to remain, at 0 and ending at 5 s;
    # Four (starts at 30, after the end) is dropped. A failure means the boundary cases are mishandled.
    def test_a_chapter_exactly_at_the_start_is_the_first_and_chapters_after_the_end_go(self):
        # Retime for 20 s to 25 s.
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(20), Fraction(25))
        # Only Three remains.
        self.assertEqual(self.names(moved), [(0, 'Three')])
        # Its end is clamped to the section length, 5 s.
        self.assertEqual(moved['editions'][0]['chapters'][0]['end'], 5 * 10 ** 9)

    # Scenario: cut from 11 s with no end (None). Expects Two at 0, Three at 9 s and Four at 19 s, and the child Two-a at
    # 1 s to 4 s (12 - 11 and 15 - 11). A failure means an open-ended cut loses chapters or children are not moved with their parent.
    def test_children_follow_their_parent_and_an_open_end_keeps_the_rest(self):
        # No end means "to the end of the file".
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(11), None)
        # Starts shifted by 11 s; Two is in force at 11 s so it starts at 0.
        self.assertEqual(self.names(moved), [(0, 'Two'), (9, 'Three'), (19, 'Four')])
        # The child of the first surviving chapter.
        child = moved['editions'][0]['chapters'][0]['children'][0]
        # It keeps its position relative to the cut start: 1 s to 4 s.
        self.assertEqual((child['start'], child['end']), (1 * 10 ** 9, 4 * 10 ** 9))


# Text of the Swift app source, read once so the contract tests can search it. No Swift is compiled or run.
APP = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# Text of the Swift file that builds output names (for the "_trimmed" suffix rule).
NAMES = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'OutputName.swift').read_text(encoding='utf-8')


# Class: package T7. It protects the agreement between the Swift app and the Python worker about what a trim job looks
# like. The app is not launched; the tests read its source text. If these fail, the app may send a job the worker
# ignores or reads wrongly, so a user's trim could be dropped or run on the whole file.
class AppContractTests(unittest.TestCase):
    """Package T7: what the app sends is what the worker reads. The app was not launched; these read its source."""

    # Helper: the names of the `let` fields of a private Swift struct, found by text. Cuts the source at the
    # struct's start, then at the first line that is just a closing brace, then takes each `    let name:` line.
    def swift_struct(self, name):
        # Text between the struct header and its closing brace line.
        body = APP.split(f'private struct {name}', 1)[1].split('\n}\n', 1)[0]
        # Four-space-indented `let name:` lines; re.M lets ^ match at each line start.
        return re.findall(r'^    let (\w+):', body, re.M)

    # Scenario: look at the job structs in the app source. Expects RemuxJob to carry an optional trim and TrimJob to have
    # exactly the six keys the worker reads, two of them known to the worker's list of carried agreements. A failure
    # means app and worker disagree on the job's shape.
    def test_the_job_carries_an_optional_trim_with_the_keys_the_worker_reads(self):
        # RemuxJob has a field named trim.
        self.assertIn('trim', self.swift_struct('RemuxJob'))
        # And it is optional (the question mark), so a job with no trim is valid.
        self.assertIn('let trim: TrimJob?', APP)
        # The keys of the trim structure.
        keys = self.swift_struct('TrimJob')
        # Exactly these, in this order.
        self.assertEqual(keys, ['start', 'end', 'unit', 'method', 'acceptedLosses', 'acceptedLossItems'])
        # The two "accepted" keys must be among the worker's CARRIED_AGREEMENTS.
        for key in ('acceptedLosses', 'acceptedLossItems'):
            # The worker must know to carry each one through the cut.
            self.assertIn(key, remux_trim.CARRIED_AGREEMENTS)

    # Scenario: look at the app's queued-job struct and its restore function. Expects the trim range to be stored and
    # put back. A failure means a stopped job returned to the list would lose its trim and could run on the whole file.
    def test_a_stopped_job_put_back_in_the_list_keeps_its_trim(self):
        # The window-less logic cannot be run here, so this reads the source: the queued job carries the section and the
        # restore puts it back, so queueing it again cannot run the whole file (or replace the original).
        self.assertIn('var trimRange: ClipRange? = nil', APP.split('private struct QueuedRemux', 1)[1].split('\n}\n', 1)[0])
        # The job builder fills it from the chosen source.
        self.assertIn('trimRange: self.trimRange(source)', APP)
        # The restore function puts it back into the table of ranges.
        self.assertIn('remuxRanges[job.source] = job.trimRange', APP.split('private func restore(', 1)[1].split('\n    }\n', 1)[0])

    # Scenario: look at the app's "trim blocker" rules and every place that uses them. Expects a trim that cannot be
    # used (sound-only output, whole-file copy) to stop the job from running and to show a reason on the row. A failure
    # means a set trim could be dropped quietly.
    def test_a_trim_that_cannot_be_used_blocks_the_job_and_says_so_on_the_row(self):
        # A set trim is never dropped quietly: a sound-only output or a whole-file copy has no section to cut.
        blocker = APP.split('fileprivate func trimBlocker', 1)[1].split('\n    }\n', 1)[0]
        # Sound-only output blocks.
        self.assertIn('selected.isAudio', blocker)
        # A format that copies the whole file blocks.
        self.assertIn('info.copiesWhole(selected.format)', blocker)
        # A job is runnable only when it has no blocker (first 400 characters after 'var runnable').
        self.assertIn('trimBlocker(source) == nil', APP.split('var runnable', 1)[1][:400])
        # Preparing jobs stops with the reason when there is a blocker.
        self.assertIn('if let why = trimBlocker(source)', APP.split('private func prepareJobs', 1)[1])
        # The row text says "Trim set but cannot be used".
        self.assertIn('Trim set but cannot be used', APP.split('fileprivate func trimLine', 1)[1].split('func queueSummary', 1)[0])
        # The queue summary returns the reason.
        self.assertIn('if let why = trimBlocker(source) { return why }', APP.split('func queueSummary', 1)[1])

    # Scenario: look for the app rules that a trim switches off replace and trash options, picks the "_trimmed" name,
    # and offers Trim and Clear Trim buttons. A failure means the app could replace or trash the original of a trimmed job.
    def test_a_trim_switches_off_replace_and_trash_and_names_the_file_trimmed(self):
        # Setting a trim turns off overwrite, trash-after-export and package (the text spans three lines).
        self.assertIn('selected.overwrite = false\n                selected.trashSourceAfterExport = false\n'
                      '                selected.package = false', APP)
        # Replace is allowed only for a plain job: not trimmed.
        self.assertIn('let replaces = !plain && !trimmed && OptionRules.replacesInPlace(', APP)
        # The name rule chosen for a trimmed job.
        self.assertIn('trimmed ? .trim', APP)
        # The trim naming rule appends _trimmed.
        self.assertIn('case .trim: return "{name}_trimmed"', NAMES)
        # The settings section titles moved to SettingsLayout.swift with the Settings sidebar (D-180).
        self.assertIn('Trimming and Joining', (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'SettingsLayout.swift').read_text(encoding='utf-8'))
        # The button that opens the trim sheet.
        self.assertIn('Button("Trim…")', APP)
        # The button that clears it.
        self.assertIn('Button("Clear Trim")', APP)

    # Scenario: run a trim job with exactly the keys the Swift app sends (text times, unit 'time', empty agreement
    # lists). Expects success and a 2 s result. A failure means the real app's job format is no longer accepted.
    @unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
    def test_a_job_made_exactly_as_the_app_makes_it_runs(self):
        # A temporary folder, removed when the test ends.
        folder = Path(tempfile.mkdtemp(dir=tempfile.gettempdir()))
        # Remove it and its contents afterwards.
        self.addCleanup(media.shutil.rmtree, folder, ignore_errors=True)
        # A source clip.
        clip = media.make_clip(folder / 'app.mp4', media.H264, 0)
        # The job with the app's own key names and time format (h:mm:ss.fff).
        job = remux_job(clip, folder / 'app_trimmed.mp4', trim={'start': '0:00:01.200', 'end': '0:00:03.000',
                                                                'unit': 'time', 'acceptedLosses': [],
                                                                'acceptedLossItems': []})
        # Run it.
        printed, failed = run_job(job)
        # No failure.
        self.assertFalse(failed, printed[-2000:])
        # The section is about 2 s.
        self.assertAlmostEqual(duration(folder / 'app_trimmed.mp4'), 2.0, delta=0.1)



# Class: protects the sound-box reader's memory use and limits: it must walk the top-level boxes by their sizes and read
# only the movie index, so a huge file never needs huge memory, a too-large index reads as unreadable, and boxes with a
# 64-bit size are understood.
class BoundedReadTests(unittest.TestCase):
    """The sound-box reader walks the top-level boxes and reads only the movie index, whatever the file size."""

    # Scenario: a file made of a real ftyp, a 3 GiB sparse mdat (takes no disk space) and the real moov. Expects the
    # reader to find the AC-3 track while using under 64 MiB of Python memory at its peak. A failure means the reader
    # loads media data into memory and could exhaust memory on large recordings.
    @unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
    def test_a_huge_sparse_mdat_is_never_read_into_memory(self):
        # tracemalloc measures Python memory use; imported here because only this test needs it.
        import tracemalloc
        # A scratch folder removed when the test ends.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # A small AC-3 audio file.
        audio = encode_audio(Path(folder.name) / 'a.ac3', 'ac3', 'stereo')
        # A small MP4 with the index at the front (faststart), from which the real boxes are taken.
        small = with_picture(Path(folder.name) / 'small.mp4', '-i', audio, ['-c:a', 'copy', '-movflags', '+faststart'])
        # Its bytes.
        data = small.read_bytes()
        # (offset, size) of its moov box.
        moov = mp4_audio_boxes.find(data, [b'moov'])[0]
        # (offset, size) of its ftyp box.
        ftyp = mp4_audio_boxes.find(data, [b'ftyp'])[0]
        # The big file to build.
        big = Path(folder.name) / 'big.mp4'
        # Write ftyp, a huge mdat header, the sparse hole, then the moov.
        with open(big, 'wb') as handle:
            # The real ftyp box.
            handle.write(data[ftyp[0]:ftyp[0] + ftyp[1]])
            # A 64-bit-size mdat header: size field 1 means "a 64-bit size follows"; total 16 + 3 GiB.
            handle.write(struct.pack('>I4sQ', 1, b'mdat', 16 + 3 * 1024 ** 3))
            # Extend the file by 3 GiB without writing data.
            handle.truncate(handle.tell() + 3 * 1024 ** 3)     # sparse: takes no disk space
            # Move to the end so the next write goes after the hole.
            handle.seek(0, 2)
            # The real moov box, now at the end of the file.
            handle.write(data[moov[0]:moov[0] + moov[1]])
        # Start measuring Python memory.
        tracemalloc.start()
        # try/finally makes sure measuring is switched off even on error.
        try:
            # Read the sound entries of the big file.
            entries = mp4_audio_boxes.audio_entries(big)
            # The second value is the peak number of bytes traced.
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            # Stop measuring.
            tracemalloc.stop()
        # The sound track was found (ac-3 is the sample-entry code of AC-3).
        self.assertEqual([e['codec'] for e in entries], ['ac-3'])
        # Peak memory stayed far below the file size (3 GiB).
        self.assertLess(peak, 64 * 1024 * 1024)

    # Scenario: a file with a moov box of 512 bytes while the reader's size limit is lowered to 100. Expects None (the
    # reader says "unreadable") instead of loading it. A failure means the size limit is not applied.
    def test_a_movie_index_that_is_too_large_is_reported_as_unreadable(self):
        # A scratch folder removed when the test ends.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The test file.
        path = Path(folder.name) / 'x.mp4'
        # A 16-byte ftyp box, then a moov box of 8 + 512 bytes full of zeros.
        path.write_bytes(struct.pack('>I4s', 16, b'ftyp') + b'isom\0\0\0\0' + struct.pack('>I4s', 8 + 512, b'moov') + b'\0' * 512)
        # Lower the limit for this test only.
        with patch.object(mp4_audio_boxes, 'MOST_MOOV', 100):
            # Too large, so the reader gives None.
            self.assertIsNone(mp4_audio_boxes.audio_entries(path))


    # Helper: builds one MP4 box. With wide=True it uses the 16-byte header form: size field 1, the type, then a 64-bit
    # size. Otherwise the plain 8-byte header (32-bit size, then the type). Returns the box bytes.
    @staticmethod
    def box(kind, payload, wide=False):
        # 64-bit size form: the 4-byte size is 1 and the real size (header 16 + payload) follows the type as 8 bytes.
        if wide:
            return struct.pack('>I4sQ', 1, kind, 16 + len(payload)) + payload
        # Plain form: 32-bit size (header 8 + payload) and the type.
        return struct.pack('>I4s', 8 + len(payload), kind) + payload

    # Scenario: a hand-built MP4 whose moov, trak, mdia, minf and stbl boxes use the 64-bit size header, holding an AC-3
    # sample entry with dec3 and SA3D boxes. Expects find() and audio_entries() to look 16 bytes into those boxes, read
    # the AC-3 track and return the SA3D payload. A failure means large files (which use 64-bit sizes) are misread.
    def test_boxes_with_a_64_bit_size_have_their_children_found_after_a_16_byte_header(self):
        # Short name for the helper.
        box = self.box
        # An AC-3 sample entry: 28 bytes of fixed audio fields, then a dec3 box and an SA3D box.
        entry = box(b'ac-3', bytes(28) + box(b'dec3', bytes([0, 0, 0, 0, 0])) + box(b'SA3D', b'\1\2'))
        # stsd (sample description): 8 bytes (version, flags, entry count) then the entry.
        stsd = box(b'stsd', bytes(8) + entry)
        # hdlr says the track is sound ('soun').
        hdlr = box(b'hdlr', bytes(8) + b'soun' + bytes(12))
        # trak > mdia > (hdlr + minf > stbl > stsd); the outer four boxes use the wide header.
        track = box(b'trak', box(b'mdia', hdlr + box(b'minf', box(b'stbl', stsd, True), True), True), True)
        # moov holding the track, also wide.
        movie = box(b'moov', track, True)
        # A tiny ftyp followed by the moov.
        data = box(b'ftyp', b'isom\0\0\0\0') + movie
        # find() sees exactly one track below moov.
        self.assertEqual(len(mp4_audio_boxes.find(data, [b'moov', b'trak'])), 1)
        # A scratch folder removed when the test ends.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # Save the bytes as a file so audio_entries can read it.
        path = Path(folder.name) / 'wide.mp4'
        path.write_bytes(data)
        # Read the sound entries.
        found = mp4_audio_boxes.audio_entries(path)
        # The AC-3 track was found.
        self.assertEqual([e['codec'] for e in found], ['ac-3'])
        # And its SA3D payload came back exactly.
        self.assertEqual(found[0]['sa3d'], b'\1\2')


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
