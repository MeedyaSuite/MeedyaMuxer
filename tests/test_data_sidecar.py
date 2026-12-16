# Check the sidecar for data the copy cannot hold (P35, F13).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on a generated recording with a data track. No real broadcast is used."""
# json parses ffprobe's JSON output.
import json
# Path handles file locations portably.
from pathlib import Path
# shutil.which finds ffmpeg and ffprobe on the PATH.
import shutil
# subprocess runs ffprobe to read packets.
import subprocess
# sys lets us extend the import path.
import sys
# tempfile makes the scratch folder that holds the generated recordings.
import tempfile
# unittest is the standard test framework.
import unittest

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable for the fixture module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Generators for small broadcast-style (MPEG transport stream) recordings.
import broadcast_fixtures as fixtures
# The worker module whose copy_plain function is under test.
import remux_helper as worker

# Truthy only when both FFmpeg tools are installed; otherwise the tests are skipped.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


# Returns the SHA-256 hash of every packet of the track whose PID (transport stream packet identifier) is pid, in order.
# A test helper: comparing hashes proves the track was copied packet for packet. Runs ffprobe twice.
def packets(path, pid):
    """The hash of every packet of the track on a PID, in order, as ffprobe reads them."""
    # First run: list every stream's index and id (the PID), parsed from JSON.
    streams = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=index,id', '-of', 'json',
                                         str(path)], capture_output=True, text=True).stdout)['streams']
    # Find the stream index whose id, read as a number (base 0 accepts 0x hex), equals the PID.
    index = next(item['index'] for item in streams if int(item['id'], 0) == pid)
    # Second run: list the packets of that stream with their SHA-256 data hash.
    text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(index), '-show_packets', '-show_entries',
                           'packet=data_hash', '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path)],
                          capture_output=True, text=True).stdout
    # Keep only the hash part of each 'data_hash=' line.
    return [line.split('data_hash=')[1] for line in text.splitlines() if 'data_hash=' in line]


# Skip all tests when FFmpeg is missing.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Protects the data-track sidecar (P35, F13): a recording's data track that an MKV/MP4/MOV cannot hold is saved unchanged as a separate '- data.ts' file beside the output.
# Failure means broadcast data could be lost, written when switched off, or an existing file overwritten.
class SidecarTests(unittest.TestCase):
    # Runs once before the tests of this class.
    @classmethod
    def setUpClass(cls):
        # A scratch folder kept for the whole class and removed in tearDownClass.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # Generate a recording with video, sound, subtitles and a data track.
        fixtures.make_recording_with_subtitles(cls.folder / 'data.ts')
        # Generate a plain 2 second recording with no data track.
        fixtures.make_recording(cls.folder / 'plain.ts', seconds=2)

    # Runs once after the last test.
    @classmethod
    def tearDownClass(cls):
        # Delete the scratch folder and everything in it.
        cls.holder.cleanup()

    # Copies the named recording to result<extension> in a fresh folder, passing options to the worker. Returns (folder, log lines).
    def copy(self, name, extension, **options):
        # A new empty folder for this copy so tests do not interfere.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Collect the worker's log lines here.
        lines = []
        # Run the worker's plain copy, sending each log line to the list.
        worker.copy_plain(self.folder / name, folder / f'result{extension}', lines.append, **options)
        # Return the folder and the log.
        return folder, lines

    # Scenario: copy the data recording to MKV, MP4 and MOV. Each must give the media file plus 'result - data.ts' holding the same data packets. Failure means the data track is lost or altered.
    def test_the_data_track_is_kept_packet_for_packet_on_its_own_pid_beside_every_output(self):
        # Repeat for each container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report which extension failed.
            with self.subTest(extension=extension):
                # Run the copy.
                folder, lines = self.copy('data.ts', extension)
                # The folder holds exactly the media file and the sidecar.
                self.assertEqual(sorted(path.name for path in folder.iterdir()),
                                 [f'result - data.ts', f'result{extension}'])
                # Hashes of the source's data packets (PID 0x102).
                original = packets(self.folder / 'data.ts', 0x102)
                # The source really has data packets, otherwise the comparison would prove nothing.
                self.assertTrue(original)
                # The sidecar's packets equal the source's.
                self.assertEqual(packets(folder / 'result - data.ts', 0x102), original)
                # The log says the sidecar holds the source's own packets.
                self.assertTrue(any("the source's own packets" in line for line in lines))

    # Scenario: the sidecar setting is off. Failure means data would be written against the person's choice, or the log would not say it was left out.
    def test_with_the_setting_off_it_is_left_out_and_the_log_says_so(self):
        # Copy with data_sidecar=False.
        folder, lines = self.copy('data.ts', '.mkv', data_sidecar=False)
        # Only the media file exists.
        self.assertEqual([path.name for path in folder.iterdir()], ['result.mkv'])
        # The log states data tracks were left out as set.
        self.assertTrue(any('Data tracks left out, as set' in line for line in lines))

    # Scenario: a recording with no data track. Failure means an empty or needless sidecar is created.
    def test_a_recording_with_no_data_gets_no_sidecar(self):
        # Copy the plain recording; the log is not needed.
        folder, _ = self.copy('plain.ts', '.mkv')
        # Only the media file exists.
        self.assertEqual([path.name for path in folder.iterdir()], ['result.mkv'])

    # Scenario: a file called 'result - data.ts' already exists. Failure means the person's file is overwritten or a half-finished output is left.
    def test_a_name_that_is_taken_stops_before_anything_is_saved(self):
        # A fresh folder.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Put somebody's file at the sidecar's name.
        (folder / 'result - data.ts').write_bytes(b'mine')
        # The copy must refuse with a RuntimeError.
        with self.assertRaises(RuntimeError):
            # Try the copy, ignoring log lines.
            worker.copy_plain(self.folder / 'data.ts', folder / 'result.mkv', lambda line: None)
        # Nothing new was written: only the existing file remains (no media output).
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['result - data.ts'])
        # The existing file's bytes are untouched.
        self.assertEqual((folder / 'result - data.ts').read_bytes(), b'mine')


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
