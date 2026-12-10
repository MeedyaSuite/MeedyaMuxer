# Tests for the worker's IAMF copy: the iamfPlan, the capabilities, the job, its clean-up and the MKV/MOV/WebM refusal (#336).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg, generated sources. The job is run through run_native_job, the same entry point the app uses. Nothing is
played on an IAMF player."""
# contextlib captures what the worker prints.
import contextlib
# io holds the captured text.
import io
# os lists the leftover files.
import os
# Path for the test folders.
from pathlib import Path
# subprocess makes the sources.
import subprocess
# sys edits the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test runner; mock replaces functions to prove which path ran.
import unittest
from unittest import mock

# src/ and tests/ on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker and the IAMF module.
import remux_helper as worker
import iamf_create
# The shared FFmpeg tools.
import media_fixtures as media
from test_iamf_create import READY, FFMPEG


# The worker's IAMF job and plan.
@unittest.skipUnless(READY, 'FFmpeg with the IAMF writer and libopus is needed')
class IamfWorkerTests(unittest.TestCase):
    # A scratch folder with a 5.1 FLAC source (16-bit) and a 5.1 AC-3 source.
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.flac = cls.make('src.mka', 'flac', ('-sample_fmt', 's16'))
        cls.ac3 = cls.make('ac3.mka', 'ac3', ())
        cls.stereo = cls.folder / 'stereo.mka'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-ac', '2', str(cls.stereo)], check=True)

    # Makes a 5.1 source of one second with the codec.
    @classmethod
    def make(cls, name, codec, extra):
        inputs, labels = [], ''
        for number in range(6):
            inputs += ['-f', 'lavfi', '-i', f'sine=f={200 + number * 100}:d=1.2:r=48000']
            labels += f'[{number}]'
        path = cls.folder / name
        subprocess.run([FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex', f'{labels}join=inputs=6:channel_layout=5.1[a]',
                        '-map', '[a]', '-c:a', codec, *extra, str(path)], check=True)
        return path

    # Runs a job through run_native_job. Returns (exit code or None, printed text).
    def run_job(self, job):
        out, err = io.StringIO(), io.StringIO()
        code = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                worker.run_native_job(job)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue() + err.getvalue()

    # Scenario: the inspection says IAMF can be made and gives an exact plan for the lossless track and a small-loss plan
    # for the compressed one, naming the checker. A failure means the app would show the wrong promise.
    def test_plan_and_capabilities(self):
        flac = worker.queue_inspection(worker.probe(self.flac), str(self.flac))
        self.assertIn('iamf-create', flac['capabilities'])
        self.assertIn('iamf-opus', flac['capabilities'])
        self.assertTrue(flac['iamfPlan']['available'])
        self.assertEqual(flac['iamfPlan']['kind'], 'exact')
        self.assertEqual(flac['iamfPlan']['layout'], '5.1')
        self.assertIn(flac['iamfPlan']['checker'], ('reference decoder', 'own read-back'))
        ac3 = worker.queue_inspection(worker.probe(self.ac3), str(self.ac3))
        self.assertEqual(ac3['iamfPlan']['kind'], 'small loss')
        self.assertGreater(ac3['iamfPlan']['estimatedBytes'], 0)
        stereo = worker.queue_inspection(worker.probe(self.stereo), str(self.stereo))
        self.assertFalse(stereo['iamfPlan']['available'])
        self.assertIn('stereo', stereo['iamfPlan']['refusals'][0])

    # Scenario: an exact job makes <name>_IAMF.mp4, says what it checked and which checker, leaves no working files and
    # does not touch the source. It must never go down the MP4 remux path (proved by making every remux step fail loudly).
    def test_exact_job_writes_a_checked_file(self):
        target = self.folder / 'exact_IAMF.mp4'
        before = self.flac.read_bytes()
        boom = mock.Mock(side_effect=AssertionError('the ordinary remux path ran'))
        with mock.patch.object(worker, 'copy_plain', boom), mock.patch.object(worker, 'copy_spliced', boom), \
                mock.patch.object(worker, 'export_audio', boom), mock.patch.object(worker, 'copy_spatial_movie', boom):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}})
        self.assertIsNone(code, text)
        self.assertTrue(target.exists())
        self.assertEqual(self.flac.read_bytes(), before)
        self.assertIn('IAMF: making an IAMF copy of track 1', text)
        self.assertIn('every channel was read back and matches the original exactly', text)
        self.assertIn('Checker used:', text)
        self.assertIn('Not checked on this Mac: playback by an IAMF player', text)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])
        groups = worker.iamf_groups(worker.probe(target))
        self.assertEqual(len(groups), 2)

    # Scenario: a loss must be agreed. Without the agreement nothing is written; with it the Opus copy is made.
    def test_small_loss_needs_agreement(self):
        target = self.folder / 'loss_IAMF.mp4'
        code, text = self.run_job({'source': str(self.ac3), 'destination': str(target), 'iamf': {}})
        self.assertEqual(code, 1)
        self.assertIn('not agreed', text)
        self.assertFalse(target.exists())
        code, text = self.run_job({'source': str(self.ac3), 'destination': str(target), 'iamf': {'agreed': True}})
        self.assertIsNone(code, text)
        self.assertIn('Opus compression at 128 kbit/s', text)
        self.assertTrue(target.exists())

    # Scenario: when the check fails, nothing is kept: no output, no working folder (D-309: never a silent success).
    def test_failed_check_keeps_nothing(self):
        target = self.folder / 'fail_IAMF.mp4'
        bad = {'ok': False, 'problems': ['the centre channel read back differently from the original'], 'method': 'x', 'lines': []}
        with mock.patch.object(iamf_create, 'verify_file', return_value=bad):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}})
        self.assertEqual(code, 1)
        self.assertIn('IAMF copy not saved: the centre channel read back differently from the original', text)
        self.assertFalse(target.exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: an existing file is never replaced, and a source nothing can be made from is refused with the reason.
    def test_existing_output_and_refusal(self):
        target = self.folder / 'taken_IAMF.mp4'
        target.write_bytes(b'precious')
        code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}})
        self.assertEqual(code, 1)
        self.assertEqual(target.read_bytes(), b'precious')
        other = self.folder / 'stereo_IAMF.mp4'
        code, text = self.run_job({'source': str(self.stereo), 'destination': str(other), 'iamf': {}})
        self.assertEqual(code, 1)
        self.assertIn('stereo', text)
        self.assertFalse(other.exists())

    # Scenario: a source that already holds IAMF cannot go to MKV, MOV or WebM (they lose the structure silently, #336);
    # MP4 is not refused by that rule. Nothing is written for the refused ones.
    def test_iamf_source_refused_for_mkv_mov_webm(self):
        made = self.folder / 'for336_IAMF.mp4'
        code, text = self.run_job({'source': str(self.flac), 'destination': str(made), 'iamf': {}})
        self.assertIsNone(code, text)
        for extension in ('.mkv', '.mov', '.webm'):
            with self.subTest(extension=extension):
                target = self.folder / f'out336{extension}'
                code, text = self.run_job({'source': str(made), 'destination': str(target)})
                self.assertEqual(code, 1)
                self.assertIn('IAMF', text)
                self.assertIn('Nothing was saved', text)
                self.assertFalse(target.exists())

    # Scenario: the capability word `iamf-check` appears only when a reference decoder with the expected self-report is there.
    # The real decoder is used when MEEDYA_IAMFDEC names one; a stand-in with an AAC word in its report must not count.
    def test_check_capability_word(self):
        stand_in = self.folder / 'iamfdec_aac'
        stand_in.write_text("#!/bin/sh\necho 'codec capability: iamf.005.005.ipcm;iamf.005.005.Opus;iamf.005.005.fLaC;"
                            "iamf.005.005.mp4a.40.2'\n")
        stand_in.chmod(0o755)
        for decoder, expected in ((str(stand_in), False), (str(self.folder / 'missing'), False)):
            with self.subTest(decoder=decoder), mock.patch.dict(os.environ, {iamf_create.REFERENCE_ENVIRONMENT: decoder}), \
                    mock.patch.object(iamf_create, 'bundled_decoder', return_value=str(self.folder / 'none')):
                report = worker.queue_inspection(worker.probe(self.flac), str(self.flac))
                self.assertEqual('iamf-check' in report['capabilities'], expected)
                self.assertEqual(report['iamfPlan']['checker'], 'own read-back')

    # Scenario: with the real decoder named by MEEDYA_IAMFDEC the word is there and the plan names the reference decoder.
    @unittest.skipUnless(iamf_create.checked_decoder(), 'MEEDYA_IAMFDEC does not name a usable reference IAMF decoder')
    def test_check_capability_word_with_the_real_decoder(self):
        report = worker.queue_inspection(worker.probe(self.flac), str(self.flac))
        self.assertIn('iamf-check', report['capabilities'])
        self.assertEqual(report['iamfPlan']['checker'], 'reference decoder')

    # Scenario: a decoder that exits 0 with no samples makes the whole job fail and keep nothing, even though FFmpeg's own
    # read-back passed. The stand-in prints the expected self-report so it is accepted as the checker.
    def test_decoder_that_plays_nothing_fails_the_job(self):
        stand_in = self.folder / 'iamfdec_zero'
        stand_in.write_text("#!/bin/sh\necho 'codec capability: iamf.005.005.ipcm;iamf.005.005.Opus;iamf.005.005.fLaC'\n"
                            "echo '===================== Get 0 samples' >&2\nexit 0\n")
        stand_in.chmod(0o755)
        target = self.folder / 'zero_IAMF.mp4'
        with mock.patch.dict(os.environ, {iamf_create.REFERENCE_ENVIRONMENT: str(stand_in)}):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}})
        self.assertEqual(code, 1)
        self.assertIn('IAMF copy not saved: the reference IAMF decoder could not play the file', text)
        self.assertFalse(target.exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: with the real decoder, an exact job and a loss-agreed Opus job are checked by it and say so.
    @unittest.skipUnless(iamf_create.checked_decoder(), 'MEEDYA_IAMFDEC does not name a usable reference IAMF decoder')
    def test_jobs_checked_with_the_real_decoder(self):
        for source, options, name in ((self.flac, {}, 'real_exact'), (self.ac3, {'agreed': True}, 'real_opus')):
            with self.subTest(name=name):
                target = self.folder / f'{name}_IAMF.mp4'
                code, text = self.run_job({'source': str(source), 'destination': str(target), 'iamf': options})
                self.assertIsNone(code, text)
                self.assertIn('reference IAMF decoder', text)
                self.assertTrue(target.exists())


if __name__ == '__main__':
    unittest.main()
