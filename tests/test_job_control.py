# Exercise stopping a worker without leaving tools or part-written files behind.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for job stopping. No media tools needed."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SOURCE))
import job_control

# A stand-in worker: stage some files, start a tool, then publish.
WORKER = textwrap.dedent('''
    import os, subprocess, sys, tempfile, time
    sys.path.insert(0, sys.argv[1])
    import job_control
    folder, mode = sys.argv[2], sys.argv[3]
    destination = os.path.join(folder, 'output')
    job_control.enable()
    job_control.watch(destination)
    try:
        with tempfile.TemporaryDirectory(dir=folder) as stage:
            tool = subprocess.Popen(('/bin/sleep', '30' if mode == 'staging' else '0'))
            if mode == 'staging':
                print(tool.pid, flush=True)
                tool.wait()
            tool.wait()
            partial = os.path.join(stage, 'partial')
            open(partial, 'w').close()
            with job_control.unstoppable():
                if mode not in ('staging', 'late'):
                    print(tool.pid, flush=True)
                    time.sleep(1)
                if mode == 'publishing':
                    os.link(partial, destination)
            if mode == 'private':
                print('not stopped', flush=True)
        print('finished', flush=True)
        if mode == 'late':
            job_control.finish()
            print('reported', flush=True)
            time.sleep(1)
    except job_control.Cancelled:
        job_control.finish()
        raise SystemExit(job_control.STOPPED)
''')


class StopTests(unittest.TestCase):
    def stop_worker(self, mode):
        with tempfile.TemporaryDirectory() as folder:
            worker = subprocess.Popen((sys.executable, '-B', '-c', WORKER, str(SOURCE), folder, mode),
                                      stdout=subprocess.PIPE, text=True)
            tool = int(worker.stdout.readline())
            worker.send_signal(signal.SIGTERM)
            output = worker.communicate(timeout=20)[0]
            return worker.returncode, output, sorted(os.listdir(folder)), tool

    def test_stop_ends_tools_and_removes_staged_files(self):
        started = time.monotonic()
        status, output, left, tool = self.stop_worker('staging')
        self.assertEqual((status, left), (job_control.STOPPED, []))
        self.assertLess(time.monotonic() - started, 15)
        self.assertNotIn('finished', output)
        with self.assertRaises(ProcessLookupError):
            os.kill(tool, 0)

    def test_stop_during_publication_lets_the_job_finish(self):
        status, output, left, _ = self.stop_worker('publishing')
        self.assertEqual((status, left), (0, ['output']))
        self.assertIn('finished', output)

    def test_a_late_stop_cannot_kill_a_finished_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = subprocess.Popen((sys.executable, '-B', '-c', WORKER, str(SOURCE), folder, 'late'),
                                      stdout=subprocess.PIPE, text=True)
            while worker.stdout.readline().strip() != 'reported':
                pass
            worker.send_signal(signal.SIGTERM)
            worker.communicate(timeout=20)
            self.assertEqual(worker.returncode, 0)

    def test_stop_held_during_a_staging_move_applies_afterwards(self):
        status, output, left, _ = self.stop_worker('private')
        self.assertEqual((status, left), (job_control.STOPPED, []))
        self.assertNotIn('not stopped', output)

    def test_staging_folders_are_removed_however_the_job_ends(self):
        job_control.reset()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(job_control.Cancelled):
                with job_control.staging('.meedya-join-', folder) as stage:
                    self.assertTrue(os.path.isdir(stage))
                    raise job_control.Cancelled()
            self.assertEqual(os.listdir(folder), [])

    def test_replacing_the_original_counts_as_published(self):
        job_control.reset()
        self.assertFalse(job_control.published())
        job_control.commit()
        self.assertTrue(job_control.published())
        job_control.reset()


if __name__ == '__main__':
    unittest.main()
