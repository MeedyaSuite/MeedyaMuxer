# The data sidecar on every route, and as the source's own packets (#181 points 2 and 3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated recordings that carry a private data track (and, in one, the programme guide)."""
# io.StringIO captures what the native job prints.
import io
# datetime builds the start time of the test programme guide event.
from datetime import datetime, timezone
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds ffmpeg and ffprobe on the search path.
import shutil
# subprocess runs ffmpeg to build the test recordings.
import subprocess
# sys: edits the import search path and is patched to capture output.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# unittest.mock is used through the unittest namespace (patch and patch.object).
import unittest.mock

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Fixtures that make television-style transport stream recordings.
import broadcast_fixtures as fixtures
# Fixtures that make Matroska parts, here a picture-subtitle (PGS) stream.
import matroska_fixtures
# The main worker module (copy_plain, raw packet reading, native job).
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are installed.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# Transport stream packet identifier (PID) 0x102 (258): the private data track in the generated recordings.
DATA_PID = 0x102


# Run ffmpeg quietly with the given arguments; raises CalledProcessError on failure. -y overwrites outputs and
# -nostdin stops it waiting for keyboard input.
def ffmpeg(*arguments):
    subprocess.run(('ffmpeg', '-v', 'error', '-y', '-nostdin', *arguments), check=True)


# Return the raw 188-byte (or 192-byte) packets of one PID in a transport stream, exactly as stored.
# Inputs: file path and the packet identifier. raw_packets yields (pid, packet bytes, something unused here).
def raw(path, pid):
    return [packet for found, packet, _ in worker.raw_packets(path) if found == pid]


# Protects the data sidecar: a recording's private data track cannot go into MKV/MP4/MOV, so the copy keeps it as a
# separate "<name> - data.ts" file holding the source's own packets, unchanged, on every route (plain copy, several
# programmes, joins, shape joins, picture subtitles) (#181 points 2 and 3). A failure means data is lost, altered or the
# sidecar blocks other outputs. Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SidecarRoutes(unittest.TestCase):
    # Make all the test recordings once, since each needs an ffmpeg run.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object, kept so tearDownClass can clean it.
        cls.holder = tempfile.TemporaryDirectory()
        # Path of the scratch folder.
        cls.folder = Path(cls.holder.name)
        # Short name for the folder in the lines below.
        f = cls.folder
        # Two 3 second recordings with subtitles and a data track.
        fixtures.make_recording_with_subtitles(f / 'one.ts', seconds=3)
        fixtures.make_recording_with_subtitles(f / 'two.ts', seconds=3)
        # Glue them end to end the way a broadcast splice would.
        fixtures.join_files(f / 'one.ts', f / 'two.ts', f / 'spliced.ts')
        # Path of a picture-subtitle (PGS) stream file.
        sup = f / 'p.sup'
        # Generate a small PGS stream into it.
        matroska_fixtures.pgs_stream(sup)
        # Two programmes, each with a data track.
        # Inputs: picture, tone and the subtitle stream, twice. Map all six streams, MPEG-2 video, AC-3 sound,
        # copied subtitles, and declare two programmes (streams 0-2 and 3-5) in an MPEG transport stream.
        ffmpeg(*fixtures.picture(2), *fixtures.tone(440, 2), '-i', str(sup), *fixtures.picture(2),
               *fixtures.tone(660, 2), '-i', str(sup), *(a for n in range(6) for a in ('-map', str(n))),
               '-c:v', 'mpeg2video', '-c:a', 'ac3', '-c:s', 'copy', '-program', 'title=One:program_num=1:st=0:st=1:st=2',
               '-program', 'title=Two:program_num=2:st=3:st=4:st=5', '-f', 'mpegts', str(f / 'programmes.ts'))
        # A recording with picture subtitles that the plain copy cannot offer (PGS) and a data track.
        fixtures.make_pgs_transport(f / 'pgs.ts')
        # Add the data stream (stream 2 of one.ts) to the PGS recording without re-encoding anything.
        ffmpeg('-i', str(f / 'pgs.ts'), '-i', str(f / 'one.ts'), '-map', '0', '-map', '1:2', '-c', 'copy',
               '-f', 'mpegts', str(f / 'pgsdata.ts'))
        # The same two recordings in two picture shapes, each with the data track.
        fixtures.make_recording_with_subtitles(f / 'wide.ts', seconds=3)
        # Path of the joined two-shape recording.
        cls.shapes = f / 'shapes.ts'
        # The two parts.
        a, b = f / 'shape-a.ts', f / 'shape-b.ts'
        # One part per shape.
        for path, aspect in ((a, '4:3'), (b, '16:9')):
            # Its own subtitle stream file next to it.
            sup2 = path.with_suffix('.sup')
            # Generate it.
            matroska_fixtures.pgs_stream(sup2)
            # Picture, tone and subtitles into one transport stream with the given aspect ratio.
            ffmpeg(*fixtures.picture(3), *fixtures.tone(440, 3), '-i', str(sup2), '-map', '0', '-map', '1', '-map', '2',
                   '-c:v', 'mpeg2video', '-aspect', aspect, '-c:a', 'ac3', '-c:s', 'copy', '-f', 'mpegts', str(path))
        # Glue the 4:3 and 16:9 parts end to end.
        fixtures.join_files(a, b, cls.shapes)

    # Remove the scratch folder after the last test.
    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    # Copy a recording into a fresh folder with the plain copy route. Inputs: file name in the scratch folder, output
    # extension, extra options for copy_plain. Returns (output folder, progress lines, final message).
    def copy(self, name, extension, **options):
        # A new empty folder per call, so outputs of different tests never mix.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Collects the progress lines.
        lines = []
        # Run the real copy.
        message = worker.copy_plain(self.folder / name, folder / f'result{extension}', lines.append, **options)
        # Hand back all three.
        return folder, lines, message

    # Check the sidecar exists and holds the source's data packets byte for byte. Inputs: source name, output
    # folder, PID of the data track. Returns the sidecar's path.
    def check_sidecar(self, name, folder, pid=DATA_PID):
        # The sidecar is named after the result file.
        sidecar = folder / 'result - data.ts'
        # It must exist; the folder listing is shown if not.
        self.assertTrue(sidecar.exists(), sorted(path.name for path in folder.iterdir()))
        # The source must really have data packets, or the comparison below would prove nothing.
        self.assertTrue(raw(self.folder / name, pid))
        # Not decoded and re-wrapped: the very bytes of the source's packets.
        self.assertEqual(raw(sidecar, pid), raw(self.folder / name, pid))
        # Return it for further checks.
        return sidecar

    # Scenario: plain copy of one recording to MKV. Failure: the sidecar lacks the PAT/PMT tables (the lists that
    # tell a player which PIDs exist), or its data packets differ from the source's.
    def test_the_sidecar_holds_the_sources_own_packets_with_pat_and_pmt(self):
        # Copy to MKV.
        folder, lines, _ = self.copy('one.ts', '.mkv')
        # Check the data packets are identical.
        sidecar = self.check_sidecar('one.ts', folder)
        # Set of every PID present in the sidecar.
        pids = {pid for pid, _, _ in worker.raw_packets(sidecar)}
        # PID 0 (the PAT) and the data PID must be there; the source's PMT PIDs may be too (the & binds tighter than |).
        self.assertEqual(pids, {0, DATA_PID} | worker.pmt_pids(self.folder / 'one.ts') & pids)
        # PID 0 is the program association table.
        self.assertIn(0, pids)
        # At least one PMT (program map table) PID is present.
        self.assertTrue(worker.pmt_pids(self.folder / 'one.ts') & pids)
        # Checksums of the data packets match the source's.
        self.assertEqual(worker.packet_sums(sidecar, {DATA_PID}), worker.packet_sums(self.folder / 'one.ts', {DATA_PID}))

    # Scenario: a Blu-ray style source with 192-byte packets (4-byte time prefix plus 188). Failure: the sidecar is
    # written with 188-byte packets and loses the prefix, or is not made.
    def test_a_192_byte_source_gives_a_192_byte_sidecar(self):
        # Make an M2TS file: -mpegts_m2ts_mode writes the 192-byte form, -streamid fixes the data stream's PID to 258.
        ffmpeg('-i', str(self.folder / 'one.ts'), '-map', '0', '-c', 'copy', '-f', 'mpegts', '-mpegts_m2ts_mode', '1',
               '-streamid', '2:258', str(self.folder / 'disc.m2ts'))
        # Copy it to MKV.
        folder, _, _ = self.copy('disc.m2ts', '.mkv')
        # The sidecar keeps the source's extension.
        sidecar = folder / 'result - data.m2ts'
        # It must exist.
        self.assertTrue(sidecar.exists(), sorted(path.name for path in folder.iterdir()))
        # Its data packets equal the source's, so the packet size was kept.
        self.assertEqual(raw(sidecar, DATA_PID), raw(self.folder / 'disc.m2ts', DATA_PID))

    # Scenario: a source whose only extra track is the programme guide (EPG). Failure: the guide is wrongly saved as
    # a data sidecar, or the log does not say that the guide was handled separately.
    def test_the_guide_is_not_kept_as_data_and_the_log_says_so(self):
        # A plain 2 second recording.
        plain = self.folder / 'plain.ts'
        fixtures.make_recording(plain, seconds=2)
        # Same recording with a guide added.
        guided = self.folder / 'guided.ts'
        # An event starting 20:30 UTC on 6 May 2026.
        start = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)
        # Add one 60-second event with a short-event descriptor (tag 0x4D): language eng, title "News", text "Text".
        fixtures.add_guide(plain, guided, events=[(start, 60, 4, [fixtures.descriptor(
            0x4D, b'eng' + bytes([4]) + b'News' + bytes([4]) + b'Text')])])
        # Copy to MKV.
        folder, lines, _ = self.copy('guided.ts', '.mkv')
        # No data sidecar may be made for a guide.
        self.assertFalse((folder / 'result - data.ts').exists(), sorted(path.name for path in folder.iterdir()))
        # A log line must mention the programme guide.
        self.assertTrue(any('programme guide' in line for line in lines), lines)

    # Scenario: save the same recording as MKV, MP4 and MOV in one folder. Failure: the sidecar made for the first
    # copy is mistaken for a clash when the second and third copies write theirs.
    def test_a_second_format_in_the_same_folder_is_not_blocked_by_the_sidecar(self):
        # A fresh folder.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Three formats in turn.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Copy, ignoring the progress lines.
            worker.copy_plain(self.folder / 'one.ts', folder / f'result{extension}', lambda line: None)
        # One shared sidecar plus the three outputs, nothing else.
        self.assertEqual(sorted(path.name for path in folder.iterdir()),
                         ['result - data.ts', 'result.mkv', 'result.mov', 'result.mp4'])

    # Scenario: the sidecar's name is already taken by an unrelated file. Failure: the person's file is overwritten.
    def test_a_different_file_at_the_sidecar_name_still_stops_the_copy(self):
        # A fresh folder.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Plant a different file where the sidecar would go.
        (folder / 'result - data.ts').write_bytes(b'mine')
        # The copy must stop with RuntimeError.
        with self.assertRaises(RuntimeError):
            worker.copy_plain(self.folder / 'one.ts', folder / 'result.mkv', lambda line: None)
        # And the planted file is untouched.
        self.assertEqual((folder / 'result - data.ts').read_bytes(), b'mine')

    # Scenario: a recording with two programmes, each with a data track, copied to MKV. Failure: the programme route
    # drops the sidecar or keeps only one programme's data.
    def test_every_programme_route_keeps_the_sidecar(self):
        # Copy to MKV.
        folder, lines, message = self.copy('programmes.ts', '.mkv')
        # Names of all outputs.
        names = sorted(path.name for path in folder.iterdir())
        # The sidecar is among them.
        self.assertIn('result - data.ts', names, names)
        # And one MKV per programme.
        self.assertEqual(len([name for name in names if name.endswith('.mkv')]), 2, names)
        # Both programmes' data tracks are in it, as the source has them.
        # PIDs 0x102 and 0x105 are the two programmes' data tracks.
        for pid in (0x102, 0x105):
            # The source has packets for it...
            self.assertTrue(raw(self.folder / 'programmes.ts', pid))
            # ...and the sidecar has the same packets (hex(pid) names the PID in a failure).
            self.assertEqual(raw(folder / 'result - data.ts', pid), raw(self.folder / 'programmes.ts', pid), hex(pid))

    # Scenario: the two-recording splice copied to MKV and MP4. Failure: the join route loses the sidecar, does not
    # say it was kept, or wrongly reports that the data was left out.
    def test_two_recordings_end_to_end_keep_the_sidecar(self):
        # Both containers.
        for extension in ('.mkv', '.mp4'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Copy.
                folder, lines, message = self.copy('spliced.ts', extension)
                # Sidecar present and identical.
                sidecar = self.check_sidecar('spliced.ts', folder)
                # The final message says the data was "kept in" the sidecar.
                self.assertIn('kept in', message)
                # No line may claim it was "left out, as set" (that wording is for the setting that turns it off).
                self.assertFalse([line for line in lines if 'left out, as set' in line], lines)

    # Scenario: the 4:3 plus 16:9 splice copied to MP4. Failure: the shape-splitting route forgets the sidecar.
    def test_recordings_of_two_picture_shapes_keep_the_sidecar(self):
        # Copy to MP4.
        folder, lines, message = self.copy('shapes.ts', '.mp4')
        # Sidecar present and identical.
        self.check_sidecar('shapes.ts', folder)

    # Scenario: run the full native job (the route used for picture subtitles) on a recording with PGS subtitles and
    # data. Failure: this route names the sidecar after a temporary file or drops it.
    def test_the_picture_subtitle_route_keeps_the_sidecar_under_the_real_name(self):
        # Destination inside a fresh folder.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'pgsdata.mkv'
        # The job as the app would send it: keep subtitles, no AAC conversion, no audio changes, no title overrides.
        job = {'source': str(self.folder / 'pgsdata.ts'), 'destination': str(out), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': []}
        # Capture printed output, point HOME at a scratch folder (so no real preferences or logs are touched), and
        # make the dependency check pass without looking for tools.
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) as printed, \
                unittest.mock.patch.dict('os.environ', {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                unittest.mock.patch.object(worker, 'check_dependencies', return_value=True):
            # Run the job in batch mode (no interactive prompts).
            worker.run_native_job(job, batch=True)
        # The sidecar must be named after the real source, not the output stem.
        sidecar = out.parent / 'pgsdata - data.ts'
        # It must exist.
        self.assertTrue(sidecar.exists(), sorted(path.name for path in out.parent.iterdir()))
        # And hold the source's data packets unchanged.
        self.assertEqual(raw(sidecar, DATA_PID), raw(self.folder / 'pgsdata.ts', DATA_PID))


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
