# Check television recordings (transport streams) in Joining and Metadata (P37, D-045, #71).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated files in a temporary folder. No real broadcast recording is used."""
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
import plain_copy
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')


def frames(path):
    text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                           'stream=nb_read_packets', '-of', 'json', str(path)), capture_output=True, text=True).stdout
    return int(json.loads(text)['streams'][0]['nb_read_packets'])


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class TelevisionJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_transport(cls.folder / 'a43.ts')
        shutil.copy(cls.folder / 'a43.ts', cls.folder / 'a43b.ts')
        fixtures.make_programmes(cls.folder / 'multi.ts')
        cls.sums = {name: digest(cls.folder / name) for name in ('a43.ts', 'a43b.ts', 'multi.ts')}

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

    def test_two_recordings_join_to_every_output_and_the_originals_and_folder_stay_clean(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                text, failed = self.join(['a43.ts', 'a43b.ts'], f'joined{extension}')
                self.assertIsNone(failed, text)
                output = self.folder / f'joined{extension}'
                self.assertEqual(frames(output), 2 * frames(self.folder / 'a43.ts'))
                self.assertIn('is a television recording', text)
                tracks = [stream['codec_type'] for stream in worker.probe(output)['streams']]
                self.assertEqual(tracks, ['video', 'audio', 'audio'])
        self.assertEqual({name: digest(self.folder / name) for name in self.sums}, self.sums)
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    def test_a_trimmed_section_of_a_recording_is_joined(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                text, failed = self.join(['a43.ts'], f'trimmed{extension}', [{'start': '1', 'end': '3'}])
                self.assertIsNone(failed, text)
                length = float(worker.probe(self.folder / f'trimmed{extension}')['format']['duration'])
                self.assertAlmostEqual(length, 2.0, delta=0.2)

    def test_a_recording_joins_after_an_mkv_clip(self):
        mkv = self.folder / 'first.mkv'
        worker.copy_plain(self.folder / 'a43.ts', mkv, lambda line: None)
        text, failed = self.join(['first.mkv', 'a43b.ts'], 'mixed.mkv')
        self.assertIsNone(failed, text)
        self.assertEqual(frames(self.folder / 'mixed.mkv'), 2 * frames(self.folder / 'a43.ts'))

    def test_a_recording_with_several_programmes_is_refused_before_anything_is_saved(self):
        text, failed = self.join(['multi.ts'], 'multi.mkv')
        self.assertIn('several programmes', failed or '')
        self.assertFalse((self.folder / 'multi.mkv').exists())
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    def test_the_join_check_reads_recordings(self):
        text, failed = self.run_job(worker.run_join_check, {
            'sources': [str(self.folder / 'a43.ts'), str(self.folder / 'a43b.ts')],
            'destination': str(self.folder / 'check.mkv')})
        self.assertIsNone(failed, text)
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith('.meedya')], [])

    def test_other_files_are_still_refused(self):
        text, failed = self.run_job(worker.run_join_job, {'sources': [str(self.folder / 'a43.ts')] and
                                                          [str(self.folder / 'log')], 'destination': 'x.mkv'})
        self.assertTrue(failed)


@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class TelevisionMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_transport(cls.folder / 'a43.ts')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def run_mode(self, mode, edits=None):
        out = io.StringIO()
        failed = None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                worker.run_metadata_job(str(self.folder / 'a43.ts'), mode, edits)
            except SystemExit:
                failed = str(report.call_args.args[1])
        return out.getvalue(), failed

    def test_metadata_reads_a_recording_and_marks_it_read_only(self):
        before = digest(self.folder / 'a43.ts')
        text, failed = self.run_mode('--metadata-inspect')
        self.assertIsNone(failed, text)
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_METADATA='))
        document = json.loads(line.split('=', 1)[1])
        self.assertEqual(len(document['tracks']), 3)
        self.assertFalse(any(track['editable'] for track in document['tracks']))
        self.assertFalse(document['replaceAllowed'])
        self.assertIn('cannot be edited', document['readOnlyReason'])
        self.assertEqual(before, digest(self.folder / 'a43.ts'))

    def test_editing_or_tagging_a_recording_is_refused_with_the_reason(self):
        for mode in ('--metadata-edit', '--metadata'):
            with self.subTest(mode=mode):
                _, failed = self.run_mode(mode, {'revision': [], 'fields': {}, 'tracks': {}})
                self.assertIn('cannot be edited or tagged in place', failed)

    def test_the_family_of_names_agrees_with_the_app(self):
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        listed = swift.split('static let television = [')[1].split(']')[0]
        self.assertEqual({item.strip().strip('"') for item in listed.split(',')},
                         {name[1:] for name in plain_copy.TELEVISION})


if __name__ == '__main__':
    unittest.main()
