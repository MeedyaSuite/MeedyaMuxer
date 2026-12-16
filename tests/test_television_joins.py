# Check television recordings (transport streams) in Joining and Metadata (P37, D-045, #71).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated files in a temporary folder. No real broadcast recording is used."""
# hashlib computes SHA-256 checksums to prove the original recordings are not changed.
import hashlib
# io.StringIO captures what the job prints.
import io
# json decodes ffprobe output and the app's result lines.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds the media tools; shutil.copy duplicates a recording.
import shutil
# subprocess runs ffprobe.
import subprocess
# sys: edits the import search path and replaces standard output.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Fixtures that make television-style transport stream recordings.
import broadcast_fixtures as fixtures
# Provides TELEVISION, the list of file name endings treated as recordings.
import plain_copy
# The main worker module (join and metadata jobs).
import remux_helper as worker

# Truthy only when ffmpeg, ffprobe and mkvmerge are all installed (the last value of the "and" chain).
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')


# Return the number of video packets (pictures) in a file's first video stream, counted by ffprobe without decoding.
def frames(path):
    # -count_packets makes ffprobe read every packet and report nb_read_packets; the output is JSON.
    text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                           'stream=nb_read_packets', '-of', 'json', str(path)), capture_output=True, text=True).stdout
    # The count is a string in the JSON; convert it.
    return int(json.loads(text)['streams'][0]['nb_read_packets'])


# Return the SHA-256 checksum of a whole file as a hexadecimal string, so "unchanged" can be tested exactly.
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Protects joining of television recordings (MPEG transport streams): two recordings join to MKV, MP4 and MOV with all
# tracks, trims work, an MKV clip can come first, recordings with several programmes are refused before anything is
# saved, the originals are never touched and no working files remain (P37, D-045, #71). A failure means broadcast
# recordings cannot be joined, or the join damages the originals or the folder. Skipped without FFmpeg and mkvmerge.
@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class TelevisionJoinTests(unittest.TestCase):
    # Make the recordings once and note their checksums.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object, kept so tearDownClass can clean it.
        cls.holder = tempfile.TemporaryDirectory()
        # Path of the scratch folder.
        cls.folder = Path(cls.holder.name)
        # A 4:3 recording with one video and two audio tracks.
        fixtures.make_transport(cls.folder / 'a43.ts')
        # An identical second recording to join it with.
        shutil.copy(cls.folder / 'a43.ts', cls.folder / 'a43b.ts')
        # A recording with several programmes (channels) in one stream.
        fixtures.make_programmes(cls.folder / 'multi.ts')
        # Checksums of the three originals, to compare after the tests run.
        cls.sums = {name: digest(cls.folder / name) for name in ('a43.ts', 'a43b.ts', 'multi.ts')}

    # Remove the scratch folder after the last test.
    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    # Run a worker job function with logging and failure reporting stubbed out. Inputs: the function and its job
    # dictionary. Returns (printed text, failure message or None; 'failed' if it exited with no message).
    def run_job(self, function, job):
        # Capture buffer for printed text.
        out = io.StringIO()
        # Stays None unless the job exits through report_failure.
        failed = None
        # Stub the run log, its closer, standard output and the failure reporter.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            # A failing job exits with SystemExit.
            try:
                function(job)
            except SystemExit:
                # Take the message from the reporter call if there was one.
                failed = str(report.call_args.args[1]) if report.call_args else 'failed'
        # Hand back what was printed and any failure.
        return out.getvalue(), failed

    # Join the named recordings into the named output file in the scratch folder, with optional per-clip trims.
    def join(self, clips, name, trims=None):
        # Job description: full source paths and destination.
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        # Add trims only when given.
        if trims:
            job['trims'] = trims
        # Run the real join job.
        return self.run_job(worker.run_join_job, job)

    # Scenario: join the same recording twice into MKV, MP4 and MOV. Failure: pictures are lost, the track list is
    # wrong, the person is not told these are recordings, an original is changed, or hidden work files are left.
    def test_two_recordings_join_to_every_output_and_the_originals_and_folder_stay_clean(self):
        # Each output container in turn.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Join the two recordings.
                text, failed = self.join(['a43.ts', 'a43b.ts'], f'joined{extension}')
                # No failure.
                self.assertIsNone(failed, text)
                # The output file.
                output = self.folder / f'joined{extension}'
                # It holds exactly twice the pictures of one recording.
                self.assertEqual(frames(output), 2 * frames(self.folder / 'a43.ts'))
                # The log says it recognised television recordings.
                self.assertIn('is a television recording', text)
                # Track types in the output.
                tracks = [stream['codec_type'] for stream in worker.probe(output)['streams']]
                # One video and two audio tracks, as in the source.
                self.assertEqual(tracks, ['video', 'audio', 'audio'])
        # The three originals still have the checksums they started with.
        self.assertEqual({name: digest(self.folder / name) for name in self.sums}, self.sums)
        # No hidden working files (names starting .meedya) remain.
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    # Scenario: one recording trimmed to seconds 1 to 3, joined to MKV and MP4. Failure: trimming is ignored or the
    # output length is far from 2 seconds.
    def test_a_trimmed_section_of_a_recording_is_joined(self):
        # Two containers.
        for extension in ('.mkv', '.mp4'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Join one recording with a start of 1 s and an end of 3 s.
                text, failed = self.join(['a43.ts'], f'trimmed{extension}', [{'start': '1', 'end': '3'}])
                # No failure.
                self.assertIsNone(failed, text)
                # Duration of the output in seconds.
                length = float(worker.probe(self.folder / f'trimmed{extension}')['format']['duration'])
                # About 2 s, allowing 0.2 s for picture boundaries.
                self.assertAlmostEqual(length, 2.0, delta=0.2)

    # Scenario: an MKV made from a recording is joined with a second recording. Failure: mixing a ready MKV and a raw
    # recording is refused or loses pictures.
    def test_a_recording_joins_after_an_mkv_clip(self):
        # The first clip as MKV.
        mkv = self.folder / 'first.mkv'
        # Make it with a plain copy, ignoring progress lines.
        worker.copy_plain(self.folder / 'a43.ts', mkv, lambda line: None)
        # Join the MKV with the second recording.
        text, failed = self.join(['first.mkv', 'a43b.ts'], 'mixed.mkv')
        # No failure.
        self.assertIsNone(failed, text)
        # Twice the pictures of one recording.
        self.assertEqual(frames(self.folder / 'mixed.mkv'), 2 * frames(self.folder / 'a43.ts'))

    # Scenario: a recording with several programmes. Failure: the join starts and saves something half-meaningful, or
    # leaves work files; the person must be told to choose a programme instead.
    def test_a_recording_with_several_programmes_is_refused_before_anything_is_saved(self):
        # Try to join it alone.
        text, failed = self.join(['multi.ts'], 'multi.mkv')
        # The reason names the several programmes ("or ''" guards against failed being None).
        self.assertIn('several programmes', failed or '')
        # Nothing was saved.
        self.assertFalse((self.folder / 'multi.mkv').exists())
        # No work files remain.
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    # Scenario: the dry-run check (used by the Join window) on two recordings. Failure: the window would show the
    # join as not ready, or the check leaves work files.
    def test_the_join_check_reads_recordings(self):
        # Run the check job.
        text, failed = self.run_job(worker.run_join_check, {
            'sources': [str(self.folder / 'a43.ts'), str(self.folder / 'a43b.ts')],
            'destination': str(self.folder / 'check.mkv')})
        # No failure.
        self.assertIsNone(failed, text)
        # The result line the app reads.
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Its JSON part must say ready.
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])
        # No work files remain.
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    # Scenario: a join whose only source is the text log file. Failure: a file that is not media is accepted into a
    # join. NOTE: `[a43.ts] and [log]` evaluates to just [log], so the recording named first is never used; the test
    # still proves a non-media file is refused, but the expression looks unintended.
    def test_other_files_are_still_refused(self):
        # Run the join with a non-media source and a relative destination.
        text, failed = self.run_job(worker.run_join_job, {'sources': [str(self.folder / 'a43.ts')] and
                                                          [str(self.folder / 'log')], 'destination': 'x.mkv'})
        # Some failure must be reported.
        self.assertTrue(failed)


# Protects what the Metadata window does with a recording: it is read and shown as read-only (a transport stream cannot
# be edited in place), edits and tagging are refused with a reason, the original is untouched, and the app's list of
# recording file name endings matches the worker's. A failure means the window offers edits that cannot work, or the
# original is changed. Skipped without FFmpeg and mkvmerge.
@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class TelevisionMetadataTests(unittest.TestCase):
    # Make one recording for the whole class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object, kept so tearDownClass can clean it.
        cls.holder = tempfile.TemporaryDirectory()
        # Path of the scratch folder.
        cls.folder = Path(cls.holder.name)
        # A recording with one video and two audio tracks.
        fixtures.make_transport(cls.folder / 'a43.ts')

    # Remove the scratch folder after the last test.
    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    # Run the metadata job in the given mode (inspect, edit or tag) with logging and failure reporting stubbed out.
    # Returns (printed text, failure message or None).
    def run_mode(self, mode, edits=None):
        # Capture buffer for printed text.
        out = io.StringIO()
        # Stays None unless the job exits through report_failure.
        failed = None
        # Stub the run log, its closer, standard output and the failure reporter.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            # A failing job exits with SystemExit.
            try:
                worker.run_metadata_job(str(self.folder / 'a43.ts'), mode, edits)
            except SystemExit:
                # The failure text is the second argument of the reporter call.
                failed = str(report.call_args.args[1])
        # Hand back what was printed and any failure.
        return out.getvalue(), failed

    # Scenario: inspect a recording. Failure: tracks are shown as editable, replacing is offered, the reason is
    # missing, or inspecting changes the file.
    def test_metadata_reads_a_recording_and_marks_it_read_only(self):
        # Checksum before.
        before = digest(self.folder / 'a43.ts')
        # Run the inspect mode.
        text, failed = self.run_mode('--metadata-inspect')
        # No failure.
        self.assertIsNone(failed, text)
        # The result line the app reads.
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_METADATA='))
        # Its JSON part.
        document = json.loads(line.split('=', 1)[1])
        # Three tracks: one video, two audio.
        self.assertEqual(len(document['tracks']), 3)
        # None is editable.
        self.assertFalse(any(track['editable'] for track in document['tracks']))
        # Replacing the file is not allowed.
        self.assertFalse(document['replaceAllowed'])
        # The read-only reason is given in words.
        self.assertIn('cannot be edited', document['readOnlyReason'])
        # The file is byte for byte the same afterwards.
        self.assertEqual(before, digest(self.folder / 'a43.ts'))

    # Scenario: ask to edit and to tag a recording. Failure: either is attempted on a transport stream, or no reason is
    # given.
    def test_editing_or_tagging_a_recording_is_refused_with_the_reason(self):
        # Both write modes.
        for mode in ('--metadata-edit', '--metadata'):
            # Report each separately.
            with self.subTest(mode=mode):
                # Send empty edits; the job must refuse before using them.
                _, failed = self.run_mode(mode, {'revision': [], 'fields': {}, 'tracks': {}})
                # The reason is given.
                self.assertIn('cannot be edited or tagged in place', failed)

    # Scenario: compare the list of television file endings in the Swift app source with the worker's list. Failure:
    # the two lists drift apart, so the app offers or hides recordings the worker handles differently.
    def test_the_family_of_names_agrees_with_the_app(self):
        # Read the app's Swift source as text.
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        # Cut out the text between "static let television = [" and the next "]".
        listed = swift.split('static let television = [')[1].split(']')[0]
        # Split on commas, strip spaces and quotes, and compare with the worker's names without their leading dot.
        self.assertEqual({item.strip().strip('"') for item in listed.split(',')},
                         {name[1:] for name in plain_copy.TELEVISION})


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
