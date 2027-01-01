# Tests of the worker's two "Fix streaming layout" commands: --layout-scan and --fix-layout (D-596).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""The scan judges and writes nothing; the fix run repairs what needs it, one bad file never ends the run, a Stop leaves finished files fixed."""
# collections: a stand-in for the disk usage tuple.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import collections
# hashlib: digests that prove a file was not touched.
import hashlib
# io: captures what the worker prints.
import io
# json: reads the result lines.
import json
# os: scratch home and links.
import os
# shutil: free space is patched for the no-room file.
import shutil
# signal: the app's Stop.
import signal
# subprocess: the real worker.
import subprocess
# sys: import path and the Python to run.
import sys
# tempfile: scratch home.
import tempfile
# unittest: the test framework.
import unittest
# Path: file paths.
from pathlib import Path
# patch: replace functions for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import job_control  # noqa: E402
import layout_repair  # noqa: E402
import layout_repair_fixtures as fixtures  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import video_preservation  # noqa: E402

# The token the app sends for a run.
TOKEN = 'layout-token-1'
# What disk_usage gives back.
Usage = collections.namedtuple('Usage', 'total used free')


# SHA-256 of a file's bytes.
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Run a worker function with its log faked and return (everything it printed, the SystemExit code or None).
def run_in_process(function, files, token=TOKEN):
    with patch.object(worker, 'start_run_log', return_value=(Path('/dev/null'), None)), patch.object(worker, 'close_run_log'), \
            patch.object(worker, 'report_failure'), patch.object(worker, 'RUN_TOKEN', token), \
            patch('sys.stdout', new_callable=io.StringIO) as printed:
        code = None
        try:
            function(files)
        except SystemExit as stopped:
            code = stopped.code
    return printed.getvalue(), code


# The JSON after one marker line's token.
def marker(text, name):
    found = [line for line in text.splitlines() if line.startswith(name + '=')]
    assert len(found) == 1, (name, text)
    head, _, body = found[0].partition('=')
    token, _, data = body.partition(':')
    assert token == TOKEN, found[0]
    return json.loads(data)


@unittest.skipUnless(fixtures.READY, 'FFmpeg with x264 is needed')
class LayoutWorkerTests(unittest.TestCase):
    # The shared files.
    @classmethod
    def setUpClass(cls):
        cls.files = fixtures.Files()

    # Remove them.
    @classmethod
    def tearDownClass(cls):
        cls.files.close()

    # A scratch home, so claims never touch the real one, and a folder for this test's files.
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        patched = patch.dict(os.environ, {'HOME': scratch.name, 'MEEDYA_LOG_DIR': scratch.name})
        patched.start()
        self.addCleanup(patched.stop)
        self.folder = Path(tempfile.mkdtemp(dir=self.files.root))

    # Put a copy of one fixture in this test's folder.
    def put(self, source, name, folder=None):
        target = (folder or self.folder) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        return target

    # A mixed folder: two bad files, one fine, and every kind of file that must be left alone or fails.
    def mixed(self):
        f = self.files
        paths = {
            'bad1': self.put(f.tail, 'bad1.mp4'), 'bad2': self.put(f.spread, 'bad2.m4v'), 'fine': self.put(f.fine, 'fine.mp4'),
            'mkv': self.put(f.fine, 'film.mkv'), 'hidden': self.put(f.tail, '.hidden.mp4'),
            'leftover': self.put(f.tail, '.meedya-old.mp4'), 'cloud': self.put(f.tail, 'cloud.mp4'),
            'noroom': self.put(f.tail, 'noroom.mp4', self.folder / 'noroom'), 'verify': self.put(f.tail, 'verify.mp4'),
            'twin': self.put(f.tail, 'twin.mp4')}
        (self.folder / 'link.mp4').symlink_to(paths['fine'])
        paths['link'] = self.folder / 'link.mp4'
        os.link(paths['twin'], self.folder / 'twin-other-name.mp4')
        return paths

    # Patches that make the placeholder, the no-room and the failed-comparison files behave as named.
    def conditions(self):
        real_flags, real_usage, real_check = layout_repair._flags, shutil.disk_usage, mp4_edits._check_fast_start

        def flags(path):
            return video_preservation.DATALESS_FLAG if Path(path).name == 'cloud.mp4' else real_flags(path)

        def usage(path):
            return Usage(1, 1, 0) if Path(path).name == 'noroom' else real_usage(path)

        def check(source, *arguments, **keywords):
            if Path(source).name == 'verify.mp4':
                raise ValueError('the samples differ')
            return real_check(source, *arguments, **keywords)
        return (patch.object(layout_repair, '_flags', flags), patch.object(shutil, 'disk_usage', usage),
                patch.object(mp4_edits, '_check_fast_start', check))

    # A run over every kind of file: counts, wording, and the files that were not fixed are byte for byte as they were.
    def test_a_mixed_run_counts_every_file_and_touches_only_the_bad_ones(self):
        paths = self.mixed()
        before = {name: digest(path) for name, path in paths.items() if name != 'link'}
        order = ['bad1', 'bad2', 'fine', 'mkv', 'hidden', 'leftover', 'link', 'twin', 'cloud', 'noroom', 'verify']
        patches = self.conditions()
        with patches[0], patches[1], patches[2]:
            text, code = run_in_process(worker.run_layout_job, [str(paths[name]) for name in order])
        self.assertIsNone(code)
        result = marker(text, 'MEEDYA_LAYOUT_RESULT')
        self.assertEqual((result['fixed'], result['fine'], result['skipped'], result['failed']), (2, 1, 6, 2), text)
        self.assertEqual((result['notReached'], result['stopped']), (0, False))
        self.assertEqual(len(result['reasons']), 8)
        self.assertEqual({item['state'] for item in result['reasons']}, {'skipped', 'failed'})
        self.assertIn('bad1.mp4: fixed (', text)
        self.assertIn('fine.mp4: already fine, not changed', text)
        self.assertIn('twin.mp4: has two names (hard link), not changed', text)
        self.assertIn('cloud.mp4: only in the cloud, not on this Mac; skipped', text)
        self.assertIn('verify.mp4: could not fix: the samples differ. The file was not changed.', text)
        self.assertIn('noroom.mp4: could not fix: needs ', text)
        self.assertIn('MEEDYA_RUN_SUMMARY=' + TOKEN + ':', text)
        # Fixed files are fine now; every other file is exactly as it was.
        for name in ('bad1', 'bad2'):
            self.assertEqual(mp4_edits.layout_state(paths[name])[0], 'fine')
        for name in set(before) - {'bad1', 'bad2'}:
            self.assertEqual(digest(paths[name]), before[name], name)
        # No working folder is left in any folder.
        for place in (self.folder, self.folder / 'noroom'):
            self.assertEqual([item.name for item in place.iterdir() if item.name.startswith('.meedya-layout-')], [])

    # Nothing fixed and one failed: the run ends with status 1, and still prints its result.
    def test_nothing_fixed_and_a_failure_exits_with_one(self):
        path = self.put(self.files.tail, 'noroom.mp4', self.folder / 'noroom')
        patches = self.conditions()
        with patches[1]:
            text, code = run_in_process(worker.run_layout_job, [str(path)])
        self.assertEqual(code, 1)
        self.assertEqual(marker(text, 'MEEDYA_LAYOUT_RESULT')['failed'], 1)

    # Only fine and skipped files: status 0.
    def test_only_fine_files_exit_with_zero(self):
        path = self.put(self.files.fine, 'fine.mp4')
        text, code = run_in_process(worker.run_layout_job, [str(path)])
        self.assertIsNone(code)
        self.assertEqual(marker(text, 'MEEDYA_LAYOUT_RESULT')['fine'], 1)

    # The scan judges, writes nothing and never downloads: counts, bytes, and untouched files.
    def test_the_scan_counts_and_writes_nothing(self):
        paths = self.mixed()
        before = {name: digest(path) for name, path in paths.items() if name != 'link'}
        cloud_folder = self.files.root / 'Library' / 'CloudStorage' / 'Dropbox'
        cloud_folder.mkdir(parents=True, exist_ok=True)
        synced = cloud_folder / 'synced.mp4'
        shutil.copyfile(self.files.tail, synced)
        order = ['bad1', 'bad2', 'fine', 'mkv', 'link', 'twin', 'cloud']
        patches = self.conditions()
        with patches[0]:
            text, code = run_in_process(worker.run_layout_scan, [str(paths[name]) for name in order] + [str(synced)])
        self.assertIsNone(code)
        scan = marker(text, 'MEEDYA_LAYOUT_SCAN')
        self.assertEqual((scan['fine'], scan['needsFix'], scan['hardLinked']), (1, 2, 1))
        self.assertEqual((scan['cloudOnly']['count'], scan['inCloudFolder']['count']), (1, 1))
        self.assertGreater(scan['cloudOnly']['bytes'], 0)
        self.assertGreater(scan['inCloudFolder']['bytes'], 0)
        self.assertEqual(scan['largestNeeded'], max(paths['bad1'].stat().st_size, paths['bad2'].stat().st_size))
        self.assertTrue(scan['free'] and all(item['free'] > 0 for item in scan['free']))
        states = {Path(item['path']).name: item['state'] for item in scan['files']}
        self.assertEqual(states['bad1.mp4'], 'index at end')
        self.assertEqual(states['bad2.m4v'], 'spread')
        self.assertEqual(states['fine.mp4'], 'fine')
        self.assertEqual(states['cloud.mp4'], 'skipped')
        self.assertTrue(all('words' in item and 'bytes' in item for item in scan['files']))
        for name in set(before):
            self.assertEqual(digest(paths[name]), before[name], name)

    # The real worker, stopped (SIGTERM) while the second of three files is being rewritten.
    def test_a_stop_during_the_second_file_keeps_the_first_fixed_and_the_rest_unchanged(self):
        three = [self.put(self.files.tail, f'film{number}.mp4') for number in (1, 2, 3)]
        before = [digest(path) for path in three]
        settings = json.dumps({'key': '', 'pin': '', 'runToken': TOKEN, 'metadataEdits': json.dumps({'files': [str(p) for p in three]})})
        env = dict(os.environ, MEEDYA_INSTANCE='', MEEDYA_COPY='')
        process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'src' / 'engine' / 'remux_helper.py'), '--settings-input',
                                    '--fix-layout'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, env=env, start_new_session=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        process.stdin.write(settings + '\n')
        process.stdin.flush()
        lines, sent = [], False
        # Read the worker's lines; send the Stop at the first progress figure that belongs to the second file.
        for line in process.stdout:
            lines.append(line.rstrip('\n'))
            if not sent and line.startswith('MEEDYA_PROGRESS='):
                value = float(line.split('=')[1])
                if 0.36 <= value < 0.64:
                    process.send_signal(signal.SIGTERM)
                    sent = True
        process.wait(timeout=60)
        text = '\n'.join(lines)
        self.assertTrue(sent, text)
        self.assertEqual(process.returncode, 130, text + process.stderr.read())
        result = marker(text, 'MEEDYA_LAYOUT_RESULT')
        self.assertEqual((result['fixed'], result['stopped'], result['notReached']), (1, True, 2), text)
        self.assertIn('Stopped at your request. 1 file was already fixed and stays fixed. The file in progress was not changed.', text)
        self.assertEqual(mp4_edits.layout_state(three[0])[0], 'fine')
        self.assertEqual([digest(path) for path in three[1:]], before[1:])
        self.assertEqual([item.name for item in self.folder.iterdir() if item.name.startswith('.meedya-')], [])

    # A Stop that lands right after a file's "fixed" line must not count that file a second time.
    def test_a_stop_on_the_fixed_line_counts_the_file_once(self):
        one = self.put(self.files.tail, 'one.mp4')
        two = self.put(self.files.tail, 'two.mp4')
        real = worker.progress

        # Behave as a Stop arriving while the "fixed" line is written.
        def stopping(text, *arguments, **keywords):
            if text.startswith('one.mp4: fixed ('):
                raise job_control.Cancelled()
            return real(text, *arguments, **keywords)
        with patch.object(worker, 'progress', stopping):
            text, code = run_in_process(lambda files: self.run_and_expect_stop(files), [str(one), str(two)])
        result = marker(text, 'MEEDYA_LAYOUT_RESULT')
        self.assertEqual((result['fixed'], result['stopped'], result['notReached']), (1, True, 2), text)
        self.assertEqual(mp4_edits.layout_state(two)[0], 'index at end')

    # Run the layout job and swallow the Stop that the test raised.
    def run_and_expect_stop(self, files):
        try:
            worker.run_layout_job(files)
        except job_control.Cancelled:
            pass

    # A request that is not {"files": [...]} is refused with a plain line and status 1.
    def test_a_bad_request_is_refused(self):
        for given in ('not json', json.dumps({'files': 'x'}), json.dumps({})):
            with patch.object(worker, 'start_run_log', return_value=(Path('/dev/null'), None)), \
                    patch('sys.stderr', new_callable=io.StringIO) as written:
                with self.assertRaises(SystemExit) as stopped:
                    worker.layout_files({'metadataEdits': given})
            self.assertEqual(stopped.exception.code, 1)
            self.assertIn('Layout:', written.getvalue())


if __name__ == '__main__':
    unittest.main()
