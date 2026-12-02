# Check the plain copy of transport streams and program streams (P28, E.1 step 7 first half).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. No real broadcast or disc recording is used."""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import plain_copy
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


class MessageTests(unittest.TestCase):
    def test_damage_messages_are_read_and_others_stop(self):
        text = ('[in#0/mpegts @ 0x1] [warning] Packet corrupt (stream = 0, dts = 126000).\n'
                '[in#0/mpegts @ 0x1] [warning] corrupt input packet in stream 0\n'
                '[mov @ 0x2] [warning] track 1: codec frame size is not set\n'
                '[out#0/mp4 @ 0x3] [error] Error muxing a packet\n')
        damaged, stopping = plain_copy.read_messages(text)
        self.assertEqual(damaged, [(0, Fraction(7, 5))])
        self.assertEqual(len(stopping), 1)
        self.assertIn('Error muxing', stopping[0])

    def test_damage_is_named_in_seconds(self):
        sentence = plain_copy.say_damage([(0, Fraction(7, 5)), (1, Fraction(7, 5)), (0, Fraction(9, 5))])
        self.assertIn('1.40 s, 1.80 s', sentence)
        self.assertIn('nothing was removed or repaired', sentence)
        self.assertEqual(plain_copy.say_damage([]), '')

    def test_timing_repair_prediction(self):
        steady = [(45000 + number * 2880, 2880) for number in range(6)]
        self.assertIsNone(plain_copy.timing_repair(steady))
        slipped = steady[:3] + [(steady[4][0], 2880)] + steady[4:]
        new, changed = plain_copy.timing_repair(slipped)
        self.assertEqual(changed, [3])
        self.assertEqual(new, [time for time, _ in steady[:5]] + [steady[5][0]])

    def test_timing_repair_refuses_what_it_cannot_prove(self):
        # The first frame shares a time: nothing is known before it.
        with self.assertRaises(ValueError):
            plain_copy.timing_repair([(100, 2880), (100, 2880), (2980, 2880)])
        # The repaired time would not sit on the grid between the neighbours.
        with self.assertRaises(ValueError):
            plain_copy.timing_repair([(0, 2880), (2880, 2880), (2880 + 1000, 2880), (2880 + 1000, 2880)])
        with self.assertRaises(ValueError):
            plain_copy.timing_repair([(0, None), (None, None)])


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class GeneratedCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_transport(cls.folder / 'a43.ts')
        fixtures.make_damaged(cls.folder / 'a43.ts', cls.folder / 'damaged.ts')
        fixtures.make_program(cls.folder / 'prog.vob', late=(30000,))
        shutil.copy(cls.folder / 'prog.vob', cls.folder / 'prog.mpg')
        shutil.copy(cls.folder / 'prog.vob', cls.folder / 'clip.evo')
        fixtures.make_program(cls.folder / 'clean.vob')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        lines = []
        message = worker.copy_plain(self.folder / name, out, lines.append)
        self.assertTrue(out.exists())
        return out, lines, message

    def sound_steps(self, path, stream):
        text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(stream), '-show_entries',
                               'packet=pts_time', '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout
        times = [Fraction(line) for line in text.split()]
        return {round(float(b - a), 4) for a, b in zip(times, times[1:])}

    def test_the_damaged_file_failed_with_stop_on_error(self):
        # The parent behaviour, kept as the proof that the fixture reproduces the fault.
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-i', str(self.folder / 'damaged.ts'),
                                 '-map', '0', '-c', 'copy', '-f', 'null', '-'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('corrupt input packet', result.stderr)

    def test_damaged_recording_is_copied_to_every_output_and_the_times_are_named(self):
        source = worker.packet_hashes(self.folder / 'damaged.ts')
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, lines, message = self.copy('damaged.ts', extension)
                self.assertTrue(any('damaged at 1.40 s, 1.80 s' in line for line in lines), lines)
                self.assertIn('Saved and verified 3 track', message)
                self.assertEqual(len(worker.packet_hashes(out)), len(source))

    def test_a_clean_transport_stream_reports_no_damage(self):
        _, lines, _ = self.copy('a43.ts', '.mp4')
        self.assertFalse([line for line in lines if 'damaged' in line])

    def test_another_error_still_stops_a_transport_copy(self):
        command = [worker.tool('ffmpeg'), '-v', 'level+warning', '-nostdin', '-i', str(self.folder / 'a43.ts'),
                   '-map', '0', '-c', 'copy', '-f', 'mp4', '-n', str(self.folder / 'no-such-folder' / 'x.mp4')]
        with self.assertRaises(RuntimeError):
            worker.copy_damaged(command, lambda line: None)

    def test_program_stream_fault_is_reproduced_without_the_repair(self):
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-fflags', '+genpts', '-i',
                                 str(self.folder / 'prog.vob'), '-map', '0', '-c', 'copy', '-f', 'mp4',
                                 str(self.folder / 'plain.mp4'), '-y'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Non-monotonic DTS', result.stderr)

    def test_program_streams_copy_to_every_output_with_even_sound_times(self):
        for name in ('prog.mpg', 'prog.vob', 'clip.evo'):
            for extension in ('.mp4', '.mov', '.mkv'):
                with self.subTest(name=name, extension=extension):
                    out, lines, _ = self.copy(name, extension)
                    self.assertTrue(any('corrected to the frame grid' in line for line in lines), lines)
                    for stream in (1, 2):
                        steps = self.sound_steps(out, stream)
                        # MKV keeps millisecond times, so a frame of 32 ms may be 31 or 33.
                        limit = {0.032, 0.031, 0.033} if extension == '.mkv' else {0.032}
                        self.assertLessEqual(steps, limit, steps)

    def test_repair_changes_only_times_and_leaves_clean_files_alone(self):
        out, lines, _ = self.copy('clean.vob', '.mp4')
        self.assertFalse([line for line in lines if 'frame grid' in line])
        source = worker.track_digests(self.folder / 'prog.vob', plain_copy.media_tracks(worker.probe(self.folder / 'prog.vob')))
        out, _, _ = self.copy('prog.vob', '.mp4')
        written = worker.track_digests(out, plain_copy.media_tracks(worker.probe(out)))
        self.assertEqual(list(source.values()), list(written.values()))


if __name__ == '__main__':
    unittest.main()
