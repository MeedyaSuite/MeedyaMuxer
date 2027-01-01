# The contract between the worker and the app (b110, D-570): the app's readers are fed the worker's REAL output, so a name or a format that differs fails a test.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Real small clips are checked and joined by the real worker; its failure lines, comparison line and summary lines go to a fixture file; a Swift
program (tests/worker_app_contract_check.swift) reads the fixture with the app's own parsing code (JoinChecking.swift, JoinRefusal.swift, RunLogText.swift)
and compares every field with what the worker sent. A second test fails when the app's list of row fields and the worker's `pairing_table` keys drift apart.
A failure here means the app would misread, or ignore, something the worker says."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import preference_guard
import remux_helper as worker
import test_completion_action as harness
import test_join_per_track as per_track
from srclayout import src_folder
from test_join_drift_forecast import make_clip
from test_join_sound_hole_check import with_hole

AC3, MP3 = ('ac3', '5.1'), ('mp3', 'stereo')
TOKEN = 'contract-token-1'
# Every Swift file the check needs, as the app compiles them.
SWIFT_FILES = ['JoinChecking.swift', 'JoinRefusal.swift', 'RunLogText.swift', 'JoinAudioChoice.swift', 'JoinSoundDrift.swift', 'LossNotice.swift', 'SettingsStore.swift']


def run_worker(function, job, token=None):
    """Runs one worker entry point with its log faked, and returns everything it printed (a refusal ends in SystemExit, which is expected)."""
    with patch.object(worker, 'start_run_log', return_value=(Path('/dev/null'), None)), patch.object(worker, 'close_run_log'), \
            patch.object(worker, 'report_failure'), patch.object(worker, 'RUN_TOKEN', token), patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            function(job)
        except SystemExit:
            pass
    return printed.getvalue()


def line_with(text, mark):
    """The one line that starts with `mark`."""
    found = [line for line in text.splitlines() if line.startswith(mark)]
    assert len(found) == 1, (mark, text)
    return found[0]


@unittest.skipUnless(per_track.READY and shutil.which('swiftc'), 'FFmpeg with the needed encoders, mkvmerge and swiftc are required')
class WorkerToAppContract(unittest.TestCase):
    """The worker's real lines through the app's real readers."""

    def test_the_apps_readers_agree_with_the_workers_real_output(self):
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made).resolve()
            good = make_clip(folder / 'good.mov', 3, [AC3, MP3], seed=0)
            holey = with_hole(make_clip(folder / 'raw.mov', 3, [AC3, MP3], seed=2), folder / 'holey.mkv', 0)
            holey2 = with_hole(make_clip(folder / 'raw2.mov', 3, [AC3, MP3], seed=3), folder / 'holey2.mkv', 0)
            few = make_clip(folder / 'few.mov', 3, [AC3], seed=1)
            # (a) Two holes in two clips going to MOV: the check's own refusal line and the job's (with its token).
            refused = {'sources': [str(good), str(holey), str(holey2)], 'destination': str(folder / 'o.mov')}
            check_line = line_with(run_worker(worker.run_join_check, refused), 'MEEDYA_JOIN_REFUSED=')
            job_line = line_with(run_worker(worker.run_join_job, refused, TOKEN), f'MEEDYA_JOIN_REFUSED={TOKEN}:')
            payload = json.loads(check_line[len('MEEDYA_JOIN_REFUSED='):])
            self.assertGreaterEqual(len(payload['blockers']), 2)
            self.assertEqual(set(payload['blockers'][0]), {'reason', 'kind', 'clip', 'track', 'fixes'})
            # (b) and (c) A comparison with a track pairing, and what it read about holes.
            compared = line_with(run_worker(worker.run_join_check, {'sources': [str(good), str(few)], 'destination': str(folder / 'p.mov')}), 'MEEDYA_JOIN_CHECK=')
            comparison = json.loads(compared[len('MEEDYA_JOIN_CHECK='):])
            self.assertTrue(comparison['pairing']['rows'])
            self.assertTrue(comparison['soundHoleFacts'])
            # (c) The two summary lines.
            output = folder / 'finished.mov'
            output.write_bytes(b'x' * 1234)
            with patch.object(worker, 'RUN_TOKEN', TOKEN):
                summary_ok = worker.run_summary_line('join', 3.2, None, [output])
                summary_failed = worker.run_summary_line('join', 1.0, ValueError('A hole in the sound.'), [])
            fixture = {'token': TOKEN, 'checkRefusedLine': check_line, 'jobRefusedLine': job_line, 'expectedBlockers': payload['blockers'],
                       'expectedReason': payload['reason'], 'expectedUseMKV': payload['useMKV'], 'checkLine': compared,
                       'expectedRows': comparison['pairing']['rows'], 'expectedSoundHoleFacts': comparison['soundHoleFacts'],
                       'summaryOk': summary_ok, 'summaryFailed': summary_failed, 'summaryBytes': 1234, 'summaryReason': 'A hole in the sound.'}
            fixture_file = folder / 'fixture.json'
            fixture_file.write_text(json.dumps(fixture))
            program = folder / 'check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings', '-target', f'{harness.ARCH}-apple-macos13.0',
                 '-module-cache-path', str(folder / 'cache'), *[str(harness.SRC / src_folder(name) / name) for name in SWIFT_FILES],
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'worker_app_contract_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = preference_guard.run(self, [program, fixture_file], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


class FieldListsDoNotDrift(unittest.TestCase):
    """The app's list of row fields and the worker's keys are the same set."""

    def test_the_apps_row_fields_are_the_workers_pairing_table_keys(self):
        movies = [per_track.movie(per_track.track('ac3', 1, 'eng', bit_rate='448000')), per_track.movie(per_track.track('ac3', 1, 'eng', bit_rate='448000'))]
        from fractions import Fraction
        rows = worker.suggest_layout(movies, [Fraction(5), Fraction(5)])
        worker_keys = set(worker.pairing_table([Path('a.mkv'), Path('b.mkv')], movies, rows)['rows'][0])
        swift = (ROOT / 'src' / 'apple' / 'JoinChecking.swift').read_text(encoding='utf-8')
        block = swift[swift.index('struct Row: Decodable {'):]
        block = block[:block.index('\n        }')]
        app_keys = set(re.findall(r'^\s+let (\w+):', block, re.M))
        self.assertEqual(app_keys, worker_keys, f'only in the app: {app_keys - worker_keys}; only in the worker: {worker_keys - app_keys}')


import layout_repair_fixtures as layout_fixtures


@unittest.skipUnless(layout_fixtures.READY, 'FFmpeg with x264 is needed')
class LayoutLinesFormat(unittest.TestCase):
    """The two Fix streaming layout lines (D-596): the token in front, and exactly the fields the app's reader will decode.
    The Swift reader is added with the app side of the feature; this pins what it must read."""

    def test_the_scan_and_result_lines_have_the_agreed_token_and_fields(self):
        files = layout_fixtures.Files()
        self.addCleanup(files.close)
        home = tempfile.mkdtemp(dir=files.root)
        bad, fine = files.copy(files.tail), files.copy(files.fine)
        with patch.dict(os.environ, {'HOME': home}):
            scan_text = run_worker(worker.run_layout_scan, [str(bad), str(fine)], TOKEN)
            job_text = run_worker(worker.run_layout_job, [str(bad), str(fine)], TOKEN)
        scan = json.loads(line_with(scan_text, f'MEEDYA_LAYOUT_SCAN={TOKEN}:')[len(f'MEEDYA_LAYOUT_SCAN={TOKEN}:'):])
        self.assertEqual(set(scan), {'files', 'fine', 'needsFix', 'cannotTell', 'notSupported', 'skipped', 'hardLinked', 'cloudOnly',
                                     'inCloudFolder', 'largestNeeded', 'free'})
        self.assertEqual(set(scan['files'][0]), {'path', 'state', 'words', 'bytes'})
        self.assertEqual(set(scan['cloudOnly']), {'count', 'bytes'})
        self.assertEqual(set(scan['free'][0]), {'path', 'needed', 'largest', 'free', 'usable'})
        result = json.loads(line_with(job_text, f'MEEDYA_LAYOUT_RESULT={TOKEN}:')[len(f'MEEDYA_LAYOUT_RESULT={TOKEN}:'):])
        self.assertEqual(set(result), {'fixed', 'fine', 'skipped', 'failed', 'notReached', 'stopped', 'reasons'})
        self.assertEqual((result['fixed'], result['fine']), (1, 1))
        self.assertTrue(line_with(job_text, f'MEEDYA_RUN_SUMMARY={TOKEN}:'))
        self.assert_the_apps_decoders_read_these_lines(files, scan, result, scan_text, job_text)

    @unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
    def assert_the_apps_decoders_read_these_lines(self, files, scan, result, scan_text, job_text):
        """The worker's real lines go through the app's real decoders (src/apple/LayoutFix.swift) and its result sentence is checked."""
        fixture = {'token': TOKEN, 'scanLines': scan_text.splitlines(), 'resultLines': job_text.splitlines(), 'scan': scan, 'result': result,
                   'expectedNote': '1 fixed, 1 already fine.'}
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made).resolve()
            fixture_file = folder / 'layout-fixture.json'
            fixture_file.write_text(json.dumps(fixture))
            program = folder / 'layout-check'
            apple = ROOT / 'src' / 'apple'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings', '-module-cache-path', str(folder / 'cache'),
                 str(apple / 'LayoutFix.swift'), str(apple / 'DroppedFiles.swift'), str(apple / 'EngineLines.swift'),
                 str(ROOT / 'tests' / 'layout_fix_check.swift'), '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program), '-', str(fixture_file)], capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertTrue(ran.stdout.strip().endswith('OK'), ran.stdout)


if __name__ == '__main__':
    unittest.main()
