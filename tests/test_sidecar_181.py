# The data sidecar on every route, and as the source's own packets (#181 points 2 and 3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated recordings that carry a private data track (and, in one, the programme guide)."""
import io
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import matroska_fixtures
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
DATA_PID = 0x102


def ffmpeg(*arguments):
    subprocess.run(('ffmpeg', '-v', 'error', '-y', '-nostdin', *arguments), check=True)


def raw(path, pid):
    return [packet for found, packet, _ in worker.raw_packets(path) if found == pid]


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SidecarRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        f = cls.folder
        fixtures.make_recording_with_subtitles(f / 'one.ts', seconds=3)
        fixtures.make_recording_with_subtitles(f / 'two.ts', seconds=3)
        fixtures.join_files(f / 'one.ts', f / 'two.ts', f / 'spliced.ts')
        sup = f / 'p.sup'
        matroska_fixtures.pgs_stream(sup)
        # Two programmes, each with a data track.
        ffmpeg(*fixtures.picture(2), *fixtures.tone(440, 2), '-i', str(sup), *fixtures.picture(2),
               *fixtures.tone(660, 2), '-i', str(sup), *(a for n in range(6) for a in ('-map', str(n))),
               '-c:v', 'mpeg2video', '-c:a', 'ac3', '-c:s', 'copy', '-program', 'title=One:program_num=1:st=0:st=1:st=2',
               '-program', 'title=Two:program_num=2:st=3:st=4:st=5', '-f', 'mpegts', str(f / 'programmes.ts'))
        # A recording with picture subtitles that the plain copy cannot offer (PGS) and a data track.
        fixtures.make_pgs_transport(f / 'pgs.ts')
        ffmpeg('-i', str(f / 'pgs.ts'), '-i', str(f / 'one.ts'), '-map', '0', '-map', '1:2', '-c', 'copy',
               '-f', 'mpegts', str(f / 'pgsdata.ts'))
        # The same two recordings in two picture shapes, each with the data track.
        fixtures.make_recording_with_subtitles(f / 'wide.ts', seconds=3)
        cls.shapes = f / 'shapes.ts'
        a, b = f / 'shape-a.ts', f / 'shape-b.ts'
        for path, aspect in ((a, '4:3'), (b, '16:9')):
            sup2 = path.with_suffix('.sup')
            matroska_fixtures.pgs_stream(sup2)
            ffmpeg(*fixtures.picture(3), *fixtures.tone(440, 3), '-i', str(sup2), '-map', '0', '-map', '1', '-map', '2',
                   '-c:v', 'mpeg2video', '-aspect', aspect, '-c:a', 'ac3', '-c:s', 'copy', '-f', 'mpegts', str(path))
        fixtures.join_files(a, b, cls.shapes)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension, **options):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        lines = []
        message = worker.copy_plain(self.folder / name, folder / f'result{extension}', lines.append, **options)
        return folder, lines, message

    def check_sidecar(self, name, folder, pid=DATA_PID):
        sidecar = folder / 'result - data.ts'
        self.assertTrue(sidecar.exists(), sorted(path.name for path in folder.iterdir()))
        self.assertTrue(raw(self.folder / name, pid))
        # Not decoded and re-wrapped: the very bytes of the source's packets.
        self.assertEqual(raw(sidecar, pid), raw(self.folder / name, pid))
        return sidecar

    def test_the_sidecar_holds_the_sources_own_packets_with_pat_and_pmt(self):
        folder, lines, _ = self.copy('one.ts', '.mkv')
        sidecar = self.check_sidecar('one.ts', folder)
        pids = {pid for pid, _, _ in worker.raw_packets(sidecar)}
        self.assertEqual(pids, {0, DATA_PID} | worker.pmt_pids(self.folder / 'one.ts') & pids)
        self.assertIn(0, pids)
        self.assertTrue(worker.pmt_pids(self.folder / 'one.ts') & pids)
        self.assertEqual(worker.packet_sums(sidecar, {DATA_PID}), worker.packet_sums(self.folder / 'one.ts', {DATA_PID}))

    def test_a_192_byte_source_gives_a_192_byte_sidecar(self):
        ffmpeg('-i', str(self.folder / 'one.ts'), '-map', '0', '-c', 'copy', '-f', 'mpegts', '-mpegts_m2ts_mode', '1',
               '-streamid', '2:258', str(self.folder / 'disc.m2ts'))
        folder, _, _ = self.copy('disc.m2ts', '.mkv')
        sidecar = folder / 'result - data.m2ts'
        self.assertTrue(sidecar.exists(), sorted(path.name for path in folder.iterdir()))
        self.assertEqual(raw(sidecar, DATA_PID), raw(self.folder / 'disc.m2ts', DATA_PID))

    def test_the_guide_is_not_kept_as_data_and_the_log_says_so(self):
        plain = self.folder / 'plain.ts'
        fixtures.make_recording(plain, seconds=2)
        guided = self.folder / 'guided.ts'
        start = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)
        fixtures.add_guide(plain, guided, events=[(start, 60, 4, [fixtures.descriptor(
            0x4D, b'eng' + bytes([4]) + b'News' + bytes([4]) + b'Text')])])
        folder, lines, _ = self.copy('guided.ts', '.mkv')
        self.assertFalse((folder / 'result - data.ts').exists(), sorted(path.name for path in folder.iterdir()))
        self.assertTrue(any('programme guide' in line for line in lines), lines)

    def test_a_second_format_in_the_same_folder_is_not_blocked_by_the_sidecar(self):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        for extension in ('.mkv', '.mp4', '.mov'):
            worker.copy_plain(self.folder / 'one.ts', folder / f'result{extension}', lambda line: None)
        self.assertEqual(sorted(path.name for path in folder.iterdir()),
                         ['result - data.ts', 'result.mkv', 'result.mov', 'result.mp4'])

    def test_a_different_file_at_the_sidecar_name_still_stops_the_copy(self):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        (folder / 'result - data.ts').write_bytes(b'mine')
        with self.assertRaises(RuntimeError):
            worker.copy_plain(self.folder / 'one.ts', folder / 'result.mkv', lambda line: None)
        self.assertEqual((folder / 'result - data.ts').read_bytes(), b'mine')

    def test_every_programme_route_keeps_the_sidecar(self):
        folder, lines, message = self.copy('programmes.ts', '.mkv')
        names = sorted(path.name for path in folder.iterdir())
        self.assertIn('result - data.ts', names, names)
        self.assertEqual(len([name for name in names if name.endswith('.mkv')]), 2, names)
        # Both programmes' data tracks are in it, as the source has them.
        for pid in (0x102, 0x105):
            self.assertTrue(raw(self.folder / 'programmes.ts', pid))
            self.assertEqual(raw(folder / 'result - data.ts', pid), raw(self.folder / 'programmes.ts', pid), hex(pid))

    def test_two_recordings_end_to_end_keep_the_sidecar(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                folder, lines, message = self.copy('spliced.ts', extension)
                sidecar = self.check_sidecar('spliced.ts', folder)
                self.assertIn('kept in', message)
                self.assertFalse([line for line in lines if 'left out, as set' in line], lines)

    def test_recordings_of_two_picture_shapes_keep_the_sidecar(self):
        folder, lines, message = self.copy('shapes.ts', '.mp4')
        self.check_sidecar('shapes.ts', folder)

    def test_the_picture_subtitle_route_keeps_the_sidecar_under_the_real_name(self):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'pgsdata.mkv'
        job = {'source': str(self.folder / 'pgsdata.ts'), 'destination': str(out), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': []}
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) as printed, \
                unittest.mock.patch.dict('os.environ', {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                unittest.mock.patch.object(worker, 'check_dependencies', return_value=True):
            worker.run_native_job(job, batch=True)
        sidecar = out.parent / 'pgsdata - data.ts'
        self.assertTrue(sidecar.exists(), sorted(path.name for path in out.parent.iterdir()))
        self.assertEqual(raw(sidecar, DATA_PID), raw(self.folder / 'pgsdata.ts', DATA_PID))


if __name__ == '__main__':
    unittest.main()
