# Tests for the worker's IAMF copy: the iamfPlan, the capabilities, the job, its clean-up and the MKV/MOV/WebM refusal (#336).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg, generated sources. The job is run through run_native_job, the same entry point the app uses. Nothing is
played on an IAMF player."""
# contextlib captures what the worker prints.
import contextlib
# errno names the "this drive cannot make hard links" error.
import errno
# io holds the captured text.
import io
# os lists the leftover files.
import os
# Path for the test folders.
from pathlib import Path
# shutil finds MediaInfo.
import shutil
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
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker and the IAMF module.
import remux_helper as worker
import iamf_create
# The shared FFmpeg tools.
import media_fixtures as media
from test_iamf_create import READY, FFMPEG, FFPROBE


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
    # Without a real reference decoder (MEEDYA_IAMFDEC) a stand-in path is used as "the checker" and its decoder step passes,
    # so the other checks of the job are still tried. `checker=False` leaves the real situation alone.
    def run_job(self, job, checker=True):
        out, err = io.StringIO(), io.StringIO()
        code = None
        real_checked, real_problems = iamf_create.checked_decoder, iamf_create.reference_problems
        stand_in = '/stand-in/iamfdec'
        patches = []
        if checker and not real_checked():
            patches = [mock.patch.object(iamf_create, 'checked_decoder', lambda *a, **k: real_checked(*a, **k) or stand_in),
                       mock.patch.object(iamf_create, 'reference_problems',
                                         lambda decoder, *a, **k: [] if decoder == stand_in else real_problems(decoder, *a, **k))]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    worker.run_native_job(job)
                except SystemExit as stop:
                    code = stop.code
        return code, out.getvalue() + err.getvalue()

    # Scenario: with no usable reference decoder the job refuses plainly and saves nothing, however well FFmpeg's own read-back
    # would have gone (D-309: a copy is never saved unchecked).
    def test_no_checker_means_no_copy(self):
        target = self.folder / 'nochecker_IAMF.mp4'
        with mock.patch.object(iamf_create, 'checked_decoder', return_value=None):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}}, checker=False)
        self.assertEqual(code, 1)
        self.assertIn('The IAMF checker is missing', text)
        self.assertFalse(target.exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: the DTS-HD extension substream flag is how DTS-HD is stored, so it is not a "matrix" flag that stops an IAMF copy;
    # a real mark (Dolby Surround) still is, and it is named without the storage flag.
    def test_dts_hd_storage_flag_is_not_a_matrix_flag(self):
        # A made-up DTS-HD Master Audio 5.1 track.
        stream = {'index': 1, 'codec_type': 'audio', 'codec_name': 'dts', 'profile': 'DTS-HD MA', 'channels': 6,
                  'channel_layout': '5.1(side)', 'sample_rate': '48000', 'bits_per_raw_sample': '24'}
        movie = {'streams': [stream], 'format': {}}
        # Flag sets as stream_flags returns them: only the DTS-HD extension substream is there.
        only_storage = {(('substream', True),): 200}
        # Both a Dolby Surround mark and the storage flag.
        with_surround = {(('dsurmod', 2), ('substream', True)): 200}
        for found, expected in ((only_storage, None), (with_surround, 'Dolby Surround (Pro Logic)')):
            # Name the case on failure.
            with self.subTest(expected=expected), mock.patch.object(worker.audio_flags, 'stream_flags', return_value=found):
                # The facts the IAMF rules read.
                facts = worker.iamf_candidates(movie, '/x/file.mkv', dict(worker.iamf_settings))[0][1]
                # The storage flag alone leaves no matrix; a real mark is named without it.
                self.assertEqual(facts['matrix'], expected)

    # Scenario: inspection looks only at the first seconds of a Dolby or DTS track for matrix flags, never the whole film.
    def test_inspection_reads_only_the_start_for_flags(self):
        with mock.patch.object(worker.audio_flags, 'stream_flags', return_value={}) as flags:
            worker.queue_inspection(worker.probe(self.ac3), str(self.ac3))
        self.assertTrue(flags.called)
        for call in flags.call_args_list:
            self.assertEqual(call.kwargs.get('seconds'), worker.IAMF_FLAG_SECONDS)
        self.assertLessEqual(worker.IAMF_FLAG_SECONDS, 10)

    # Scenario: the job examines its candidate track for Auro-3D, and a track that could not be checked is refused (D-069),
    # so a 24-bit lossless track is never turned into a lossy copy that loses heights silently.
    def test_unchecked_auro_track_is_refused(self):
        target = self.folder / 'auro_IAMF.mp4'

        def cannot_check(label, path, movie, tracks, report=None):
            for track in tracks:
                worker.mark_unchecked_auro(track)
            return []
        with mock.patch.object(worker, 'detect_auro', side_effect=cannot_check) as detect, \
                mock.patch.object(worker, 'may_carry_auro', return_value=True):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target),
                                       'iamf': {'coding': 'lossy', 'agreed': True}})
        self.assertTrue(detect.called)
        self.assertEqual(code, 1)
        self.assertIn('could not be checked for Auro-3D', text)
        self.assertFalse(target.exists())

    # Scenario: a track found to hold Auro-3D is refused too.
    def test_auro_track_is_refused(self):
        target = self.folder / 'auro2_IAMF.mp4'

        def finds_it(label, path, movie, tracks, report=None):
            for track in tracks:
                track['auro'] = True
            return []
        with mock.patch.object(worker, 'detect_auro', side_effect=finds_it), mock.patch.object(worker, 'may_carry_auro', return_value=True):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}})
        self.assertEqual(code, 1)
        self.assertIn('Auro-3D', text)
        self.assertFalse(target.exists())

    # Scenario: a drive that cannot make hard links (exFAT, a share) still gets the file, through the publish fallbacks, and
    # an existing file is still never replaced.
    def test_publishes_on_a_drive_without_hard_links(self):
        target = self.folder / 'nolink_IAMF.mp4'
        real_link = os.link

        def refuse(source, destination, *a, **k):
            if str(destination) == str(target):
                raise OSError(errno.ENOTSUP, 'Operation not supported')
            return real_link(source, destination, *a, **k)
        with mock.patch.object(os, 'link', side_effect=refuse):
            code, text = self.run_job({'source': str(self.flac), 'destination': str(target), 'iamf': {}})
        self.assertIsNone(code, text)
        self.assertTrue(target.exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])
        self.assertIn('library.publish_file(partial, destination)',
                      Path(worker.__file__).read_text(encoding='utf-8').split('def run_iamf_job')[1].split('def queue_inspection')[0])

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
        self.assertIn('IAMF: making an IAMF copy of sound track 1', text)
        self.assertIn('every channel was read back and matches the original exactly', text)
        self.assertIn('Checker used:', text)
        self.assertIn('Not checked: playback on a real IAMF device', text)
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
        self.assertIn('Opus compression at 104 kbit/s', text)
        self.assertTrue(target.exists())

    # Scenario: a real dialogue level in the source is copied into the IAMF file and logged; the default -31 is never copied
    # (#561). The written field is read back with FFprobe (-27 dB reads as -6912/256).
    @unittest.skipUnless(shutil.which('mediainfo'), 'MediaInfo is needed')
    def test_dialogue_level_copied_only_when_real(self):
        steady = self.make('dn27.mka', 'ac3', ('-dialnorm', '-27'))
        target = self.folder / 'dn27_IAMF.mp4'
        code, text = self.run_job({'source': str(steady), 'destination': str(target), 'iamf': {'agreed': True}})
        self.assertIsNone(code, text)
        self.assertIn('measured', text)
        self.assertIn("dialogue level -27 LKFS copied from the source's dialogue normalisation", text)
        shown = subprocess.run([FFPROBE, '-v', 'error', '-show_stream_groups', '-of', 'json', str(target)],
                               capture_output=True, text=True, check=True).stdout
        self.assertIn('-6912/256', shown)
        # The default (-31) means "never set": nothing is copied and the log says so.
        target = self.folder / 'dn31_IAMF.mp4'
        code, text = self.run_job({'source': str(self.ac3), 'destination': str(target), 'iamf': {'agreed': True}})
        self.assertIsNone(code, text)
        self.assertIn('no dialogue level was copied (the dialogue normalisation is -31 dB, which means it was never set)', text)
        shown = subprocess.run([FFPROBE, '-v', 'error', '-show_stream_groups', '-of', 'json', str(target)],
                               capture_output=True, text=True, check=True).stdout
        self.assertNotIn('-6912/256', shown)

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

    # Scenario (b85 regression, the owner's real run of 13 December 2026): a 5.1 source WITH CHAPTERS used to fail with "FL and FR
    # came back 0 samples long", because FFmpeg 9.1 cannot read back an MP4 that holds both a chapter track and IAMF streams. The
    # job now writes the IAMF file without chapters, says so, and the reference decoder reads it back at full length.
    @unittest.skipUnless(iamf_create.checked_decoder(), 'MEEDYA_IAMFDEC does not name a usable reference IAMF decoder')
    def test_a_source_with_chapters_gives_a_full_length_copy(self):
        meta = self.folder / 'chapters.txt'
        meta.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=600\ntitle=One\n'
                        '[CHAPTER]\nTIMEBASE=1/1000\nSTART=600\nEND=1200\ntitle=Two\n')
        chaptered = self.folder / 'chaptered.mka'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(self.ac3), '-i', str(meta), '-map', '0', '-map_chapters', '1',
                        '-c', 'copy', str(chaptered)], check=True)
        target = self.folder / 'chaptered_IAMF.mp4'
        code, text = self.run_job({'source': str(chaptered), 'destination': str(target), 'iamf': {'agreed': True}})
        self.assertIsNone(code, text)
        # The real decoder really ran, and the chapters were left out on purpose and said so.
        self.assertIn('reference IAMF decoder', text)
        self.assertIn('2 chapters of the source are not copied into the IAMF file', text)
        # Read back by FFmpeg: every substream is as long as the source's sound (1.2 s at 48 kHz).
        for stream in range(4):
            done = subprocess.run([FFMPEG, '-nostats', '-nostdin', '-v', 'info', '-i', str(target), '-map', f'0:{stream}',
                                   '-af', 'astats=metadata=0:reset=0', '-f', 'null', '-'], capture_output=True, text=True)
            # Opus works in 960-sample frames, so the length may differ by less than one frame; the fault gave 0.
            self.assertLess(abs(iamf_create.parse_stats(done.stderr)['count'] - 57600), 960, done.stderr[-300:])


if __name__ == '__main__':
    unittest.main()
