# P1-C and P2-B: the app's side of the loss notice and the lossless companion settings (#217, #218, #219).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here, so nothing in a dialog was clicked. What is checked is the part that
can be: src/LossNotice.swift and src/CompanionPlans.swift are built with tests/loss_notice_check.swift (no window is
opened, no dialog is run), and the check reads what the worker really printed for generated files. The worker's
output comes from `queue_inspection`, `run_join_check` and `run_native_job` on generated clips.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and ffprobe."""
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import loss_items
import media_fixtures as media
import preference_guard
import remux_helper as worker
import test_audio_companions_219 as companion_tests
import test_loss_items as loss_tests

make_clip, make_wav = companion_tests.make_clip, companion_tests.make_wav
CHROMA, READY, encode_hevc = loss_tests.CHROMA, loss_tests.READY, loss_tests.encode_hevc

SWIFTC = shutil.which('swiftc')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
NEW_FILES = ('LossNotice.swift', 'CompanionPlans.swift', 'SettingsStore.swift')


def app_sources():
    """The Swift files BuildApp.command builds into the app, in its order."""
    line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
    return re.findall(r'"\$sources/([A-Za-z]+\.swift)"', line)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class AppBuild(unittest.TestCase):
    def test_every_swift_file_of_the_app_is_in_the_build_list_and_all_of_them_type_check(self):
        listed = app_sources()
        for name in NEW_FILES:
            self.assertIn(name, listed, f'{name} is not in the BuildApp.command source list')
            self.assertTrue((ROOT / 'src' / name).exists())
        with tempfile.TemporaryDirectory() as folder:
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5',
                 '-target', subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
                 + '-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 *[str(ROOT / 'src' / name) for name in listed]], capture_output=True, text=True, timeout=600)
        self.assertEqual(built.returncode, 0, built.stderr[-3000:])


@unittest.skipUnless(SWIFTC and READY, 'swiftc, FFmpeg with x264 and x265, and MKVToolNix are needed')
class FromTheWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name).resolve()
        cls.program = cls.folder / 'loss-notice-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-module-cache-path', str(cls.folder / 'cache'), *[str(ROOT / 'src' / name) for name in NEW_FILES],
             str(ROOT / 'tests' / 'loss_notice_check.swift'), str(ROOT / 'tests' / 'memory_settings.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=600)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])
        # A titled HEVC MKV whose wrapper alone states a chroma location (the loss that is predicted and real).
        cls.case_b = cls.folder / 'b.mkv'
        encode_hevc(cls.case_b, '-x265-params', 'log-level=none', '-metadata:s:a:0', 'title=English stereo')
        media.run('mkvpropedit', cls.case_b, '--edit', 'track:v1', '--set', 'chroma-siting-horizontal=1',
                  '--set', 'chroma-siting-vertical=1')
        cls.second_b = cls.folder / 'b2.mkv'
        cls.second_b.write_bytes(cls.case_b.read_bytes())
        # PCM 7.1 with a different tone in every channel, in MOV: a lossless source ALAC cannot hold as it stands.
        wav = cls.folder / 'seven-one.wav'
        make_wav(wav)
        cls.seven = cls.folder / 'seven.mov'
        make_clip(cls.seven, wav, 'pcm_s24le')

    def check(self, *arguments):
        done = preference_guard.run(self, [self.program, *arguments], timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.rstrip().endswith('PASSED'), done.stdout)
        return json.loads(done.stdout.splitlines()[0]) if done.stdout.startswith(('{', '[')) else done.stdout

    def inspection(self, path, name):
        info = worker.queue_inspection(worker.probe(path), str(path))
        target = self.folder / name
        target.write_text(json.dumps(info), encoding='utf-8')
        return info, target

    def run_job(self, source, **more):
        output = Path(tempfile.mkdtemp(dir=self.folder)) / 'out.mp4'
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], **more}
        printed, status = io.StringIO(), 0
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            try:
                worker.run_native_job(job, batch=True)
            except SystemExit as stopped:
                status = stopped.code
        return output, printed.getvalue(), status

    def join_check(self, clips, extension):
        job = {'sources': [str(clip) for clip in clips], 'destination': str(self.folder / f'x.{extension}')}
        printed = io.StringIO()
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'):
            worker.run_join_check(job)
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        return json.loads(line.split('=', 1)[1])

    # The pure rules.
    def test_the_rules_of_the_notice_hold(self):
        self.check('rules')

    # What the app reads from an inspection.
    def test_the_app_reads_the_workers_items_and_words_them_as_the_worker_does(self):
        info, path = self.inspection(self.case_b, 'inspection-b.json')
        read = self.check('items', path, 'MP4')
        self.assertEqual(read['ids'], [CHROMA])
        self.assertEqual((read['kinds'], read['severities'], read['values']), (['chroma-location'], ['playback'], ['top-left']))
        self.assertEqual(read['summary'], '1 affects playback or quality')
        self.assertEqual(read['warning'], 'MP4 cannot keep 1 detail (affects playback or quality).')
        self.assertEqual(read['groups'], ['Video track 1 · HEVC 320×240'])
        self.assertTrue(read['spoken'].startswith('Video track 1, HEVC 320×240. Affects playback or quality. '
                                                  'Colour sample position (chroma location), top-left. Not kept.'))
        self.assertEqual(read['roundTripIds'], [CHROMA])
        self.assertFalse(read['cosmeticOnly'])
        # A worker without the new field is read through the old names, which keep their meaning and are not cosmetic.
        self.assertEqual(read['legacyIds'], info['detailLoss']['MP4'])
        self.assertFalse(read['legacyAnyCosmetic'])
        # A format with nothing lost says nothing.
        self.assertEqual(self.check('items', path, 'MKV')['ids'], [])

    def test_every_kind_of_item_the_worker_can_make_is_read_and_its_line_is_rebuilt_the_same(self):
        phrases = loss_tests.Table(methodName='samples').samples()
        sample = {'lossItems': {'MP4': loss_items.items_from_phrases(phrases, None, 'MP4')}, 'detailLoss': {'MP4': phrases}}
        path = self.folder / 'inspection-all.json'
        path.write_text(json.dumps(sample), encoding='utf-8')
        read = self.check('items', path, 'MP4')
        self.assertEqual(read['ids'], [item['id'] for item in sample['lossItems']['MP4']])
        self.assertEqual(read['severities'], [item['severity'] for item in sample['lossItems']['MP4']])
        # Most serious first, as the worker sorts them.
        order = ['unrecoverable', 'playback', 'cosmetic']
        ranks = [order.index(level) for level in read['severities']]
        self.assertEqual(ranks, sorted(ranks))
        for level in order:
            self.assertIn(level, read['severities'], 'the sample holds every severity')
        counts = {level: read['severities'].count(level) for level in order}
        words = {'unrecoverable': 'cannot be recovered', 'playback': 'affects playback or quality', 'cosmetic': 'cosmetic'}
        self.assertEqual(read['summary'], ' · '.join(f'{counts[level]} {words[level]}' for level in order if counts[level]))

    def test_what_the_app_sends_back_is_accepted_by_the_worker_and_logged(self):
        info, path = self.inspection(self.case_b, 'inspection-send.json')
        shown = info['lossItems']['MP4']
        file = self.folder / 'shown.json'
        file.write_text(json.dumps(shown), encoding='utf-8')
        sent = json.loads(subprocess.run([str(self.program), 'echo', str(file)], capture_output=True, text=True,
                                         timeout=60).stdout.splitlines()[0])
        self.assertEqual([item['id'] for item in sent], [item['id'] for item in shown])
        self.assertEqual([item['text'] for item in sent], [item['text'] for item in shown])
        output, text, status = self.run_job(self.case_b, accept_metadata_loss=[item['id'] for item in sent],
                                            accept_losses=sent)
        self.assertFalse(status, text)
        self.assertTrue(output.exists())
        self.assertIn('Details this copy will not keep, agreed before it started (1):', text)
        self.assertIn(f'- {shown[0]["text"]}', text)

    def test_a_job_stopped_for_an_unagreed_detail_is_read_and_can_be_run_again_with_it_agreed(self):
        output, text, status = self.run_job(self.case_b)
        self.assertTrue(status)
        self.assertFalse(output.exists())
        log = self.folder / 'stopped.txt'
        log.write_text(text, encoding='utf-8')
        read = self.check('unagreed', log)
        self.assertEqual(read['ids'], [CHROMA])
        self.assertTrue(read['agreeable'])

    # What the app reads from a join check.
    def test_the_join_check_losses_are_read_before_the_join_and_sent_back_as_ids(self):
        found = self.join_check([self.case_b, self.second_b], 'mp4')
        path = self.folder / 'join-check.json'
        path.write_text(json.dumps(found), encoding='utf-8')
        read = self.check('join', path)
        self.assertEqual(read['ids'], [CHROMA])
        self.assertEqual(read['files'], ['b.mkv'])
        self.assertEqual(read['severities'], ['playback'])
        self.assertEqual(read['sent'], 1)
        # Nothing to list for MKV: the check carries an empty list, which is not the same as no list.
        empty = self.join_check([self.case_b, self.second_b], 'mkv')
        path.write_text(json.dumps(empty), encoding='utf-8')
        self.assertEqual(self.check('join', path)['ids'], [])
        # An older worker's check has no losses at all; the app then falls back to the notices.
        del empty['losses']
        path.write_text(json.dumps(empty), encoding='utf-8')
        failed = subprocess.run([str(self.program), 'join', str(path)], capture_output=True, text=True)
        self.assertIn('the join check carries losses', failed.stdout)

    # The companions.
    def test_the_file_row_and_edit_options_word_the_workers_plan(self):
        info, path = self.inspection(self.seven, 'inspection-seven.json')
        self.assertIn('companion-alac', info['capabilities'])

        def row(container, alac, flac, setting):
            return self.check('companions', path, container, alac, flac, setting)

        both = row('MP4', 1, 0, 'flac-and-alac-wide')
        self.assertEqual(both['row'], 'Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide')
        self.assertEqual(both['addCodecs'], [['flac', 'alac']])
        self.assertTrue(both['space'].startswith('Together the lossless copies add up to '))
        self.assertTrue(any('FLAC 7.1 (up to' in line and 'ALAC 7.1 wide (up to' in line for line in both['lines']))
        # FLAC as well as ALAC asked for: still one FLAC and one ALAC.
        self.assertEqual(row('MKV', 1, 1, 'flac-and-alac-wide')['row'], 'Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide')
        self.assertEqual(row('MKV', 0, 1, 'skip')['row'], 'Lossless: track 2 → FLAC 7.1')
        self.assertEqual(row('MP4', 1, 0, 'flac')['row'], 'Lossless: track 2 → FLAC 7.1')
        self.assertEqual(row('MP4', 1, 0, 'alac-wide')['row'], 'Lossless: track 2 → ALAC 7.1 wide')
        self.assertEqual(row('MP4', 1, 0, 'alac-downmix')['row'], 'Lossless: track 2 → ALAC 5.1')
        # Nothing can be made: the row says so and Edit Options gives the worker's reason.
        none = row('MP4', 1, 0, 'skip')
        self.assertEqual(none['row'], 'No lossless copy for track 2 (see Edit Options)')
        self.assertTrue(any(line.startswith('No ALAC copy: Skipped:') for line in none['lines']), none['lines'])
        # MOV holds ALAC 7.1 wide but not FLAC, and says why when the setting asks for FLAC only.
        mov = row('MOV', 1, 0, 'flac-and-alac-wide')
        self.assertEqual(mov['row'], 'Lossless: track 2 → ALAC 7.1 wide')
        self.assertTrue(any('MOV cannot hold FLAC' in line for line in mov['lines']), mov['lines'])
        mov_flac = row('MOV', 1, 0, 'flac')
        self.assertEqual(mov_flac['row'], 'No lossless copy for track 2 (see Edit Options)')
        self.assertTrue(any('MOV cannot hold FLAC' in line for line in mov_flac['lines']), mov_flac['lines'])

    def test_the_apps_reading_agrees_with_the_plan_for_every_format_and_setting(self):
        info, path = self.inspection(self.seven, 'inspection-grid.json')
        for container, plans in info['companionPlans'].items():
            for setting, outcomes in plans['alac'].items():
                with self.subTest(container=container, setting=setting):
                    read = self.check('companions', path, container, 1, 0, setting)
                    expected = [sorted((add['codec'] for add in outcome['adds']), key={'flac': 0, 'alac': 1}.get)
                                for outcome in outcomes]
                    self.assertEqual(read['addCodecs'], expected)
                    self.assertEqual(read['tracks'], [outcome['track'] for outcome in outcomes])

    def test_no_plan_from_an_older_worker_leaves_the_old_wording(self):
        info, path = self.inspection(self.seven, 'inspection-older.json')
        del info['companionPlans']
        path.write_text(json.dumps(info), encoding='utf-8')
        failed = subprocess.run([str(self.program), 'companions', str(path), 'MP4', '1', '0', 'skip'],
                                capture_output=True, text=True)
        self.assertIn('the worker sent a plan for MP4', failed.stdout)


class Wiring(unittest.TestCase):
    """What the app sends and reads, by name. The app itself is not launched."""

    def test_the_job_carries_the_new_fields_and_the_old_prompts_are_gone(self):
        for text in ('let accept_metadata_loss: [String]', 'let accept_losses: [LossItem]', 'let speaker_fallback: String',
                     'accept_losses: agreed', 'speaker_fallback: selected.effectiveSpeakerFallback',
                     'options["acceptedLosses"]', 'options["acceptedLossItems"]', 'options["acceptDetailLoss"] = true',
                     'MEEDYA_UNAGREED_LOSSES=', 'LossDialog.ask(', 'LossDialog.stoppedJob(', 'LossDialog.review('):
            self.assertIn(text, APP)
        self.assertNotIn('info.detailLoss?[selected.format]', APP, 'the old approval of every predicted name is gone')
        self.assertNotIn('private func approveDetailLoss(_ files: [URL]) -> Bool {\n        let affected = files.compactMap '
                         '{ source -> (URL, String, [String])?', APP)

    def test_the_join_shows_the_losses_before_it_starts_and_an_older_worker_keeps_the_old_prompt(self):
        shown = APP.index('check.losses?.value')
        started = APP.index('["--join", json]')
        self.assertLess(shown, started)
        self.assertIn('} else if let notices = check.notices, !notices.isEmpty {', APP)
        self.assertIn('approveLeftOut(notices)', APP)

    def test_the_stopped_job_does_not_halt_the_queue(self):
        run = APP[APP.index('private func startRun'):APP.index('/// Start the Python worker')]
        self.assertIn('stoppedReviews.append(StoppedReview(job: job, items: unagreedItems))', run)
        self.assertIn('reviews += 1', run)
        self.assertNotIn('break', run.split('stoppedReviews.append')[1].split('activeJob = nil')[0])

    def test_the_new_settings_use_their_own_keys_and_every_old_key_is_kept(self):
        self.assertIn('static let choiceKey = "cosmeticLossChoice"', (ROOT / 'src/LossNotice.swift').read_text())
        self.assertIn('static let key = "alacSpeakerFallback"', (ROOT / 'src/CompanionPlans.swift').read_text())
        for key in ('trashSourceAfterExportByDefault', 'keepDataSidecar', 'preferredAACEncoder', 'fdkAACVBRMode',
                    'protectUncheckedAuroTracks', 'keepSubtitlesByDefault', 'createCEA608ByDefault',
                    'createCEA708ByDefault'):
            self.assertIn(f'"{key}"', APP)

    def test_flac_is_offered_for_mkv_and_mp4_and_never_for_mov(self):
        self.assertIn('((format == "MKV" || format == "MP4") && addFLAC, "flac")', APP)
        # The reason moved into the option rules (#388); the panel still shows the row for MOV, greyed, through them.
        self.assertIn('Not available in MOV: MOV cannot hold FLAC.', (ROOT / 'src/OptionApplicability.swift').read_text())
        self.assertIn('option("Add FLAC Companions", \\.addFLAC, .flac,', APP)


if __name__ == '__main__':
    unittest.main()
