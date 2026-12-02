# Check the sidecar for data the copy cannot hold (P35, F13).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on a generated recording with a data track. No real broadcast is used."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


def packets(path, pid):
    """The hash of every packet of the track on a PID, in order, as ffprobe reads them."""
    streams = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=index,id', '-of', 'json',
                                         str(path)], capture_output=True, text=True).stdout)['streams']
    index = next(item['index'] for item in streams if int(item['id'], 0) == pid)
    text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(index), '-show_packets', '-show_entries',
                           'packet=data_hash', '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path)],
                          capture_output=True, text=True).stdout
    return [line.split('data_hash=')[1] for line in text.splitlines() if 'data_hash=' in line]


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SidecarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_recording_with_subtitles(cls.folder / 'data.ts')
        fixtures.make_recording(cls.folder / 'plain.ts', seconds=2)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension, **options):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        lines = []
        worker.copy_plain(self.folder / name, folder / f'result{extension}', lines.append, **options)
        return folder, lines

    def test_the_data_track_is_kept_packet_for_packet_on_its_own_pid_beside_every_output(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                folder, lines = self.copy('data.ts', extension)
                self.assertEqual(sorted(path.name for path in folder.iterdir()),
                                 [f'result - data.ts', f'result{extension}'])
                original = packets(self.folder / 'data.ts', 0x102)
                self.assertTrue(original)
                self.assertEqual(packets(folder / 'result - data.ts', 0x102), original)
                self.assertTrue(any("the source's own packets" in line for line in lines))

    def test_with_the_setting_off_it_is_left_out_and_the_log_says_so(self):
        folder, lines = self.copy('data.ts', '.mkv', data_sidecar=False)
        self.assertEqual([path.name for path in folder.iterdir()], ['result.mkv'])
        self.assertTrue(any('Data tracks left out, as set' in line for line in lines))

    def test_a_recording_with_no_data_gets_no_sidecar(self):
        folder, _ = self.copy('plain.ts', '.mkv')
        self.assertEqual([path.name for path in folder.iterdir()], ['result.mkv'])

    def test_a_name_that_is_taken_stops_before_anything_is_saved(self):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        (folder / 'result - data.ts').write_bytes(b'mine')
        with self.assertRaises(RuntimeError):
            worker.copy_plain(self.folder / 'data.ts', folder / 'result.mkv', lambda line: None)
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['result - data.ts'])
        self.assertEqual((folder / 'result - data.ts').read_bytes(), b'mine')


if __name__ == '__main__':
    unittest.main()
