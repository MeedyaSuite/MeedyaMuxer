# Working folders left by a job that could not clean up are found; only plain copies are cleared by themselves
# (#315, D-147).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files in scratch folders, a worker killed with SIGKILL, and a stand-in for the Trash: the real Trash is
never used. HOME and TMPDIR must be scratch folders when this runs (the record of folders in progress is in HOME)."""
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC))
import job_control
import leftovers
import library_metadata as library
import remux_helper as worker

HOLDER = '''import sys, time
sys.path.insert(0, sys.argv[1])
import job_control
job_control.enable()
with job_control.staging(sys.argv[2], sys.argv[3]) as folder:
    open(folder + '/copy.mkv', 'wb').write(b'x' * 100000)
    if sys.argv[4] != 'copies':
        with job_control.precious(sys.argv[4]):
            print(folder, flush=True)
            time.sleep(60)
    print(folder, flush=True)
    time.sleep(60)
'''


class Base(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        self.said = []

    def worker(self, prefix='.meedya-join-', holds='copies'):
        process = subprocess.Popen([sys.executable, '-B', '-c', HOLDER, str(SRC), prefix, str(self.folder), holds],
                                   stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (process.kill(), process.wait(), process.stdout.close()))
        return process, Path(process.stdout.readline().strip())

    def kill(self, process):
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=30)

    def tidy(self):
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            leftovers.tidy(self.folder, self.said.append)
        return [item for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_LEFTOVERS=')
                for item in json.loads(line.split('=', 1)[1])]


class Killed(Base):
    def test_a_running_jobs_folder_is_never_touched_and_a_killed_jobs_copies_are_cleared(self):
        process, staging = self.worker()
        self.assertEqual(self.tidy(), [])
        self.assertTrue((staging / 'copy.mkv').exists())
        self.assertTrue(leftovers.describe(staging)['inUse'])
        with self.assertRaisesRegex(ValueError, 'running job'):
            leftovers.move_to_trash(staging, self.fail)
        # Age alone is never enough: a folder days old stays while its job runs.
        then = time.time() - 10 * 86400
        os.utime(staging, (then, then))
        job_control.sweep_staging('.meedya-join-', self.folder)
        self.assertTrue(staging.exists())
        self.kill(process)
        self.assertIn(str(staging), job_control.recorded())
        self.assertEqual(self.tidy(), [])
        self.assertFalse(staging.exists())
        self.assertIn('It held only copies', ' '.join(self.said))
        self.assertNotIn(str(staging), job_control.recorded())

    def test_a_folder_that_may_hold_more_than_copies_is_only_offered(self):
        for holds in (job_control.ORIGINAL, job_control.FINISHED):
            with self.subTest(holds):
                process, staging = self.worker('.meedya-metadata-', holds)
                self.kill(process)
                offered = self.tidy()
                self.assertEqual([item['path'] for item in offered], [str(staging)])
                self.assertEqual((offered[0]['job'], offered[0]['holds'], offered[0]['inUse']), ('Metadata save', holds, False))
                self.assertGreaterEqual(offered[0]['bytes'], 100000)
                self.assertTrue((staging / 'copy.mkv').exists())
                trash = self.folder / f'trash-{len(self.said)}'
                trash.mkdir()
                leftovers.move_to_trash(staging, lambda path: path.rename(trash / path.name))
                self.assertTrue((trash / staging.name / 'copy.mkv').exists())

    def test_the_app_finds_recorded_folders_when_it_starts(self):
        process, staging = self.worker('.meedya-copy-', job_control.FINISHED)
        self.kill(process)
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            leftovers.at_start(self.said.append)
        self.assertIn(str(staging), printed.getvalue())
        self.assertTrue(staging.exists())

    def test_a_terminated_worker_cleans_up_as_stop_does(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            process, staging = self.worker()
            process.send_signal(number)
            process.wait(timeout=60)
            self.assertFalse(staging.exists(), number)


class Careful(Base):
    def test_links_foreign_folders_and_borrowed_markers_are_left_alone(self):
        outside = self.folder / 'outside'
        outside.mkdir()
        (outside / 'precious.mkv').write_bytes(b'keep')
        parent = self.folder / 'saves'
        parent.mkdir()
        (parent / '.meedya-join-link').symlink_to(outside)
        foreign = parent / '.somebody-elses-folder'
        foreign.mkdir()
        borrowed = parent / '.meedya-join-borrowed'
        borrowed.mkdir()
        (borrowed / job_control.MARKER).write_text(json.dumps(
            {'app': 'MeedyaMuxer', 'name': '.meedya-join-other', 'holds': job_control.COPIES}))
        linked = parent / '.meedya-join-linkedmarker'
        linked.mkdir()
        (linked / job_control.MARKER).symlink_to(borrowed / job_control.MARKER)
        then = time.time() - 10 * 86400
        for path in (foreign, borrowed, linked):
            os.utime(path, (then, then))
        with patch('sys.stdout', new_callable=io.StringIO):
            leftovers.tidy(parent, self.said.append)
        # Nothing without a marker of its own is cleared; it is only offered.
        self.assertTrue(all(path.exists() for path in (foreign, borrowed, linked, outside / 'precious.mkv')))
        self.assertEqual([item['name'] for item in leftovers.in_folder(parent)],
                         ['.meedya-join-borrowed', '.meedya-join-linkedmarker'])
        for path in (parent / '.meedya-join-link', foreign, outside):
            with self.assertRaisesRegex(ValueError, 'not one of'):
                leftovers.move_to_trash(path, self.fail)

    def test_a_young_folder_without_a_marker_is_not_judged(self):
        (self.folder / '.meedya-remux-old-build').mkdir()
        self.assertEqual(leftovers.in_folder(self.folder), [])

    def test_a_publication_marks_its_folder_until_it_is_done(self):
        destination = self.folder / 'out.mkv'
        seen = []
        real = os.link

        def link(source, target):
            seen.append(job_control.read_marker(os.path.dirname(source))['holds'])
            return real(source, target)

        with job_control.staging('.meedya-join-', self.folder) as folder:
            Path(folder, 'out.mkv').write_bytes(b'done')
            with patch.object(os, 'link', link):
                library.publish_file(Path(folder, 'out.mkv'), destination)
            self.assertEqual(job_control.read_marker(folder)['holds'], job_control.COPIES)
        self.assertEqual(seen, [job_control.FINISHED])

    def test_a_replacement_that_fails_leaves_the_folder_marked(self):
        with job_control.staging('.meedya-metadata-', self.folder) as folder:
            with patch.object(worker, 'trash_original', side_effect=RuntimeError('no')):
                with self.assertRaises(RuntimeError):
                    worker.trash_original_and_publish(Path(folder, 'edited'), self.folder / 'source', ())
            self.assertEqual(job_control.read_marker(folder)['holds'], job_control.ORIGINAL)


class OneList(unittest.TestCase):
    def test_no_working_folder_can_be_made_outside_the_list(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, 'not a listed kind'):
            with job_control.staging('.meedya-new-kind-', folder):
                pass
        used = set()
        for path in SRC.glob('*.py'):
            text = path.read_text(encoding='utf-8')
            used |= set(re.findall(r"job_control\.staging\('([^']+)'", text))
            if path.name == 'job_control.py':
                continue
            # A temporary folder beside someone's file must go through job_control.staging, which marks it.
            for line in text.splitlines():
                if re.search(r'(TemporaryDirectory|mkdtemp)\([^)]*dir=[^)]*parent', line):
                    self.fail(f'{path.name}: {line.strip()}')
        self.assertLessEqual(used, set(job_control.KINDS))
        self.assertGreater(len(used), 12)

    def test_the_app_offers_and_quitting_stops_the_job(self):
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        for needed in ('"--leftovers"', '"--leftover-trash"', 'MEEDYA_LEFTOVERS=', '"Keep"', '"Move to Trash"',
                       '"Stop and Quit"', '.terminateLater', 'reply(toApplicationShouldTerminate: true)'):
            self.assertIn(needed, app)
        offer = app[app.index('private func offerLeftoversSoon'):app.index('func findLeftovers')]
        self.assertLess(offer.index('"Keep"'), offer.index('"Move to Trash"'))


if __name__ == '__main__':
    unittest.main()
