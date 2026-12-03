# Check DVD and camcorder files (program streams) in Joining (#192, D-096).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated files in a temporary folder. No real disc or camcorder file is used."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')


def frames(path):
    text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                           'stream=nb_read_packets', '-of', 'json', str(path)), capture_output=True, text=True).stdout
    return int(json.loads(text)['streams'][0]['nb_read_packets'])


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_program_stream(path, form, sound, seconds=4, hue=0):
    fixtures.ffmpeg('-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds},hue=h={hue}', '-f', 'lavfi', '-i',
                    f'sine=f={440 + hue}:d={seconds}:r=48000', '-c:v', 'mpeg2video', '-b:v', '1M', '-g', '12',
                    '-c:a', sound, '-ac', '2', '-f', form, str(path))


def stray_files(folder):
    return [path.name for path in Path(folder).iterdir() if path.name.startswith('.meedya')]


@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class ProgramStreamJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        make_program_stream(cls.folder / 'a.mpg', 'mpeg', 'mp2')
        make_program_stream(cls.folder / 'b.mpg', 'mpeg', 'mp2', hue=90)
        make_program_stream(cls.folder / 'a.vob', 'vob', 'ac3')
        make_program_stream(cls.folder / 'b.vob', 'vob', 'ac3', hue=90)
        shutil.copy(cls.folder / 'a.vob', cls.folder / 'cam.mod')
        shutil.copy(cls.folder / 'b.vob', cls.folder / 'cam.tod')
        fixtures.make_dvd_pcm(cls.folder / 'pcm.vob')
        shutil.copy(cls.folder / 'pcm.vob', cls.folder / 'pcm2.vob')
        fixtures.make_transport(cls.folder / 'tv.ts')
        data = (cls.folder / 'a.vob').read_bytes()
        cls.folder.joinpath('pieces').mkdir()
        cls.folder.joinpath('pieces', 'VTS_01_1.VOB').write_bytes(data[:len(data) // 2])
        cls.folder.joinpath('pieces', 'VTS_01_2.VOB').write_bytes(data[len(data) // 2:])
        cls.sums = {path.name: digest(path) for path in cls.folder.iterdir() if path.is_file()}

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def run_job(self, function, job):
        out = io.StringIO()
        failed = None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                function(job)
            except SystemExit:
                failed = str(report.call_args.args[1]) if report.call_args else 'failed'
        return out.getvalue(), failed

    def join(self, clips, name, trims=None):
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        if trims:
            job['trims'] = trims
        return self.run_job(worker.run_join_job, job)

    def clean(self):
        for name, value in self.sums.items():
            self.assertEqual(digest(self.folder / name), value, f'{name} changed')
        self.assertEqual(stray_files(self.folder), [])

    def test_two_mpg_clips_join_whole_to_every_output(self):
        # MP2 sound is held by MKV and MOV; MP4 takes the AC-3 pair.
        for extension, names in (('.mkv', ('a.mpg', 'b.mpg')), ('.mov', ('a.mpg', 'b.mpg')),
                                 ('.mp4', ('a.vob', 'b.vob'))):
            with self.subTest(extension=extension):
                text, failed = self.join(list(names), f'mpg{extension}')
                self.assertIsNone(failed, text)
                self.assertEqual(frames(self.folder / f'mpg{extension}'), 2 * frames(self.folder / names[0]))
                self.assertIn('a program stream', text)
        self.clean()

    def test_vob_clips_join_with_an_mkv_clip_and_a_trimmed_section(self):
        mkv = self.folder / 'first.mkv'
        worker.copy_plain(self.folder / 'a.vob', mkv, lambda line: None)
        text, failed = self.join(['first.mkv', 'b.vob'], 'mixed.mkv')
        self.assertIsNone(failed, text)
        self.assertEqual(frames(self.folder / 'mixed.mkv'), 2 * frames(self.folder / 'a.vob'))
        text, failed = self.join(['a.vob'], 'trim.mp4', [{'start': '1', 'end': '3'}])
        self.assertIsNone(failed, text)
        self.assertAlmostEqual(float(worker.probe(self.folder / 'trim.mp4')['format']['duration']), 2.0, delta=0.3)
        self.clean()

    def test_camcorder_names_are_accepted(self):
        text, failed = self.join(['cam.mod', 'cam.tod'], 'cam.mkv')
        self.assertIsNone(failed, text)
        self.assertEqual(frames(self.folder / 'cam.mkv'), 2 * frames(self.folder / 'a.vob'))
        self.clean()

    def test_dvd_sound_is_joined_as_plain_pcm(self):
        text, failed = self.join(['pcm.vob', 'pcm2.vob'], 'pcm.mkv')
        self.assertIsNone(failed, text)
        audio = [s for s in worker.probe(self.folder / 'pcm.mkv')['streams'] if s['codec_type'] == 'audio']
        self.assertEqual(audio[0]['codec_name'], 'pcm_s16le')
        self.clean()

    def test_a_program_stream_and_a_television_recording_each_take_their_own_route(self):
        text, failed = self.join(['tv.ts', 'a.vob'], 'tvps.mkv')
        # Different settings may refuse the join; either way each file is named for what it holds and none changes.
        self.assertIn('a television recording', text)
        self.assertIn('a program stream', text)
        self.clean()

    def test_a_file_that_is_neither_is_refused_by_what_it_holds(self):
        # An MKV clip with a program stream's name.
        worker.copy_plain(self.folder / 'a.vob', self.folder / 'fake.mkv', lambda line: None)
        (self.folder / 'fake.mkv').rename(self.folder / 'fake.vob')
        text, failed = self.join(['fake.vob'], 'fake.mkv')
        self.assertIn('does not hold a program stream or a television recording', failed or '')
        self.assertFalse((self.folder / 'fake.mkv').exists())
        (self.folder / 'fake.vob').unlink()
        self.assertEqual(stray_files(self.folder), [])

    def test_pieces_of_a_dvd_title_are_refused_before_anything_is_written(self):
        pieces = self.folder / 'pieces'
        job = {'sources': [str(pieces / 'VTS_01_1.VOB'), str(pieces / 'VTS_01_2.VOB')],
               'destination': str(self.folder / 'dvd.mkv')}
        text, failed = self.run_job(worker.run_join_job, job)
        self.assertIn('VTS_01_2.VOB continues VTS_01_1.VOB', failed or '')
        self.assertIn('Nothing was joined', failed or '')
        self.assertFalse((self.folder / 'dvd.mkv').exists())
        self.assertEqual(stray_files(self.folder), [])
        # The check that runs before the join refuses them for the same reason.
        text, failed = self.run_job(worker.run_join_check, dict(job))
        self.assertIn('continues', (failed or '') + text)

    def test_a_later_piece_on_its_own_says_what_it_looks_like(self):
        pieces = self.folder / 'pieces'
        text, failed = self.run_job(worker.run_join_job, {
            'sources': [str(pieces / 'VTS_01_2.VOB')], 'destination': str(self.folder / 'later.mkv')})
        self.assertFalse((self.folder / 'later.mkv').exists())
        self.assertEqual(stray_files(self.folder), [])
        # It must be refused, and with D-096's words, not a count from the copy's own check (#206).
        self.assertIn('looks like a later piece of a DVD title', failed or '', text)
        self.assertNotIn('pictures instead of', failed or '')

    def test_metadata_does_not_take_program_streams(self):
        text, failed = self.run_job(lambda job: worker.run_metadata_job(job['path'], '--metadata-inspect'),
                                    {'path': str(self.folder / 'a.vob')})
        self.assertTrue(failed)

    def test_the_join_check_reads_program_streams(self):
        text, failed = self.run_job(worker.run_join_check, {
            'sources': [str(self.folder / 'a.mpg'), str(self.folder / 'b.mpg')],
            'destination': str(self.folder / 'check.mkv')})
        self.assertIsNone(failed, text)
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])
        self.clean()


if __name__ == '__main__':
    unittest.main()
