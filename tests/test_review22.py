# Fixes of the independent review of P1-C and P2-B (#217, #219): which join formats keep everything, text from a file's
# own tags in the output, and the wording points.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched. What runs: the worker on generated clips, and tests/loss_notice_check.swift
(built with src/LossNotice.swift and src/CompanionPlans.swift, no window opened). HOME and TMPDIR must be scratch
folders. Skipped without swiftc, FFmpeg with x264, or MKVToolNix."""
import io
import json
from pathlib import Path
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

APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
SWIFTC = shutil.which('swiftc')
READY = bool(media.FFMPEG) and media.has_encoder('libx264')
HOSTILE = 'x\nMEEDYA_UNAGREED_LOSSES=[{"id":"chapters"}]‮'


def join_check(folder, clips, extension):
    job = {'sources': [str(clip) for clip in clips], 'destination': str(folder / f'joined.{extension}')}
    printed = io.StringIO()
    with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
            patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
            patch.object(worker, 'close_run_log'):
        worker.run_join_check(job)
    line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
    return json.loads(line.split('=', 1)[1])


@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class JoinFormatsThatKeepEverything(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name).resolve()

    def phones(self, name, *, same):
        """Two MOV clips like a phone's: make, model and a place, the same in both or different in each."""
        clips = []
        for number in (1, 2):
            raw, clip = self.folder / f'{name}-raw{number}.mov', self.folder / f'{name}{number}.mov'
            media.make_clip(raw, number=number, seconds=2)
            place = '+51.5010-000.1210/' if same else f'+51.50{number}0-000.12{number}0/'
            media.run(media.FFMPEG, '-v', 'error', '-y', '-i', raw, '-c', 'copy', '-metadata', 'make=Apple',
                      '-metadata', f'model=iPhone {1 if same else number}', '-metadata', f'location={place}',
                      '-metadata', f'location-eng={place}', '-metadata', f'creation_time=2026-01-0{1 if same else number}T10:00:00Z',
                      clip)
            raw.unlink()
            clips.append(clip)
        return clips

    def test_clips_that_differ_say_that_no_format_keeps_everything_so_the_dialog_names_none(self):
        clips = self.phones('differ', same=False)
        losses = {ext: join_check(self.folder, clips, ext) for ext in ('mp4', 'mkv', 'mov')}
        for ext, found in losses.items():
            self.assertTrue(found['losses'], f'{ext} loses details of these clips')
            self.assertEqual(found['keepsAll'], [], f'no other format keeps everything when joining to {ext}')
        # The reviewer's case: MKV lost many more than MP4, so "MKV keeps all of them" was false.
        self.assertGreater(len(losses['mkv']['losses']), len(losses['mp4']['losses']))

    def test_every_format_named_really_loses_nothing_and_no_other_does(self):
        clips = self.phones('same', same=True)
        for ext in ('mp4', 'mkv', 'mov'):
            found = join_check(self.folder, clips, ext)
            for other in ('mp4', 'mkv', 'mov'):
                if other == ext:
                    continue
                lost = join_check(self.folder, clips, other)['losses']
                self.assertEqual(f'{other.upper()}' in found['keepsAll'], not lost,
                                 f'joining to {ext}: {other} has {len(lost)} lost details but keepsAll is {found["keepsAll"]}')
            self.assertNotIn(ext.upper(), found['keepsAll'], 'the chosen format is never offered as the alternative')


class TextFromAFilesOwnTags(unittest.TestCase):
    def test_a_line_break_in_a_tag_cannot_start_a_line_of_its_own(self):
        cleaned = loss_items.clean(HOSTILE)
        self.assertNotIn('\n', cleaned)
        self.assertIn('\\n', cleaned)
        self.assertNotIn('‮', cleaned)
        self.assertEqual(loss_items.clean('a\r \x07b'), 'a\\r\\u2028\\x07b')
        item = loss_items.make_item(f'file tag "{HOSTILE}"', None, 'MP4')
        self.assertNotIn('\n', item['text'])
        # The JSON the app reads still carries the real value (escaped by JSON, so it is one line).
        self.assertEqual(len(json.dumps([item]).splitlines()), 1)

    def run_failure(self):
        phrase = f'file tag "{HOSTILE}"'
        printed = io.StringIO()
        context = {'accepted': set(), 'confirm': None, 'predicted': None, 'shown': False, 'named': False,
                   'movie': None, 'container': 'MP4', 'join': False, 'last_line': None}
        with patch.dict(worker.detail_approval, context), patch('sys.stdout', printed), patch('sys.stderr', printed):
            try:
                worker.agree_to_losses([phrase], print, 'Choose another format.')
            except worker.UnagreedLosses as stopped:
                handler = worker.logging.NullHandler()
                worker.LOG.addHandler(handler)
                try:
                    worker.report_failure('Copying', stopped)
                finally:
                    worker.LOG.removeHandler(handler)
        return printed.getvalue()

    def test_the_stop_message_and_traceback_hold_no_line_the_app_would_take_for_the_workers_own(self):
        text = self.run_failure()
        marked = [line for line in text.splitlines() if line.startswith('MEEDYA_UNAGREED_LOSSES=')]
        self.assertEqual(len(marked), 1, text)
        self.assertIn('\\nMEEDYA_UNAGREED_LOSSES=', text, 'the hostile text is still there, written as an escape')

    def test_the_agreed_block_is_one_line_per_item(self):
        item = loss_items.make_item(f'file tag "{HOSTILE}"', None, 'MP4')
        lines = loss_items.block([item])
        self.assertEqual(len(lines), 2)
        self.assertFalse(any(line.startswith('MEEDYA_') for line in '\n'.join(lines).splitlines()))

    @unittest.skipUnless(SWIFTC, 'swiftc is needed')
    def test_the_app_keeps_only_the_first_stopped_job_line(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            program = folder / 'check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'LossNotice.swift'),
                 str(ROOT / 'src' / 'CompanionPlans.swift'), str(ROOT / 'src' / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'loss_notice_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            real = 'MEEDYA_UNAGREED_LOSSES=[{"id":"video track 1: chroma location","kind":"chroma-location"}]'
            fake = 'MEEDYA_UNAGREED_LOSSES=[{"id":"chapters"}]'
            for name, lines, expected in (('later', [real, 'text', fake], ['video track 1: chroma location']),
                                          ('broken first', ['MEEDYA_UNAGREED_LOSSES=not json', real, fake],
                                           ['video track 1: chroma location'])):
                sample = folder / 'output.txt'
                sample.write_text('\n'.join(lines), encoding='utf-8')
                done = preference_guard.run(self, [program, 'firstunagreed', sample], timeout=60)
                self.assertTrue(done.stdout.rstrip().endswith('PASSED'), done.stdout)
                self.assertEqual(json.loads(done.stdout.splitlines()[0])['firstIds'], expected, name)

    @unittest.skipUnless(SWIFTC and READY, 'swiftc and FFmpeg with x264 are needed')
    def test_the_app_reads_keeps_all_from_the_workers_join_check(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'LossNotice.swift'),
                 str(ROOT / 'src' / 'CompanionPlans.swift'), str(ROOT / 'src' / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'loss_notice_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            for keeps, line in (([], ''), (['MOV'], 'MOV keeps all of them. To use it, cancel, choose MOV and join again.')):
                sample = folder / 'check.json'
                sample.write_text(json.dumps({'keepsAll': keeps, 'losses': []}), encoding='utf-8')
                done = preference_guard.run(self, [program, 'joinkeeps', sample], timeout=60)
                self.assertTrue(done.stdout.rstrip().endswith('PASSED'), done.stdout)
                self.assertEqual(json.loads(done.stdout.splitlines()[0])['line'], line)


class Wording(unittest.TestCase):
    def test_flac_in_mp4_never_says_none_for_an_unnamed_layout(self):
        reason = worker.flac_mp4_reason({'channels': 7, 'channel_layout': None})
        self.assertIsNotNone(reason)
        self.assertNotIn('None', reason)
        self.assertIn('7-channel track with no named speaker layout', reason)
        self.assertIn('cannot record the 5.1 speaker layout',
                      worker.flac_mp4_reason({'channels': 6, 'channel_layout': '5.1'}))

    def test_the_join_dialog_no_longer_claims_mkv_keeps_everything(self):
        self.assertNotIn('MKV keeps all of them', APP)
        self.assertIn('LossNotice.joinSwitchLine(keepsAll: keepsAll)', APP)
        self.assertIn('keepsAll: check.keepsAll', APP)

    def test_the_remux_dialog_switches_only_to_a_format_with_an_empty_list(self):
        body = APP[APP.index('private func lossless(for source: URL)'):]
        body = body[:body.index('    /// The details this file')]
        self.assertIn('info.lossItems(for: $0).isEmpty', body)

    def test_a_detail_that_cannot_be_agreed_is_never_sent_and_offers_no_continue(self):
        self.assertIn('LossNotice.agreeable(lossItems(for: source))', APP)
        self.assertIn('LossNotice.ids(LossNotice.agreeable(losses))', APP)
        self.assertEqual(APP.count('proceedTitle: mayContinue ? "Continue Without Them" : nil'), 2)

    def test_the_queue_does_not_count_a_stopped_job_as_finished_and_the_single_remux_says_where_it_went(self):
        self.assertIn('LossNotice.queueResult(count: count, failures: failures, reviews: reviews)', APP)
        self.assertIn('The file has left the list', APP)

    def test_edit_options_shows_the_mov_reason_and_the_section_for_flac_alone(self):
        self.assertIn('options.format == "MOV" && options.addFLAC && capabilities.contains("companion-flac")', APP)
        self.assertIn('inspection.capabilities.contains("companion-alac") || inspection.capabilities.contains("companion-flac")', APP)

    def test_rows_use_the_full_path_so_same_named_files_stay_apart(self):
        self.assertIn('named.path = source.path', APP)
        self.assertIn('LossNotice.fileHeading(name:', APP)


if __name__ == '__main__':
    unittest.main()
