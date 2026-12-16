# Exercise stopping a worker without leaving tools or part-written files behind.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for job stopping. No media tools needed."""
# Standard library imports: os for pids and folders, Path for paths, signal for SIGTERM, subprocess to start the stand-in worker,
# sys for the interpreter and import path, tempfile for scratch folders, textwrap to tidy the worker text, time for timing and unittest as the framework.
import os
# Path is the object-style file path.
from pathlib import Path
# signal.SIGTERM is the polite stop request the app sends to a worker.
import signal
# subprocess starts the stand-in worker as a separate process.
import subprocess
# sys.executable names the Python to run the worker with; sys.path is edited next.
import sys
# tempfile makes scratch folders.
import tempfile
# textwrap.dedent removes the indentation from the worker text below.
import textwrap
# time.monotonic measures how long the stop takes.
import time
# unittest supplies TestCase.
import unittest

# SOURCE is the project src folder, passed to the worker so it can import job_control.
SOURCE = Path(__file__).resolve().parents[1] / 'src'
# Put the src folder first so job_control is imported from the project.
sys.path.insert(0, str(SOURCE / 'engine'))
# job_control is the code under test: it turns a stop request into an orderly cancel and tidies staged files.
import job_control

# A stand-in worker: stage some files, start a tool, then publish.
# WORKER is the text of a small stand-in worker program (a string, so no comments are placed inside it). It stages a file,
# starts a /bin/sleep tool and then publishes, in one of several modes: staging (stoppable), publishing (stop must wait),
# late (stop arrives after it finished) and private (stop arrives while a protected step runs). It prints the tool's process id so the test can check the tool was ended.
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


# Tests for stopping a worker. They protect the rule that a stop ends tools and removes part-written files, but never interrupts publishing the finished output;
# a failure means leftover files, orphaned tools, a half-published result, or a stop that kills a worker that has already finished.
class StopTests(unittest.TestCase):
    # Helper: start the stand-in worker in the given mode, send it SIGTERM once it reports its tool's id, and return (exit status, output, folder contents, tool id).
    def stop_worker(self, mode):
        # A scratch folder the worker stages and publishes in.
        with tempfile.TemporaryDirectory() as folder:
            # Start a separate Python process running the worker text (-B stops it writing .pyc files).
            worker = subprocess.Popen((sys.executable, '-B', '-c', WORKER, str(SOURCE / 'engine'), folder, mode),
                                      stdout=subprocess.PIPE, text=True)
            # Read the first printed line, the sleep tool's process id.
            tool = int(worker.stdout.readline())
            # Ask the worker to stop, as the app's Stop button does.
            worker.send_signal(signal.SIGTERM)
            # Wait up to 20 seconds for it to end and collect what it printed.
            output = worker.communicate(timeout=20)[0]
            # Report the exit status, the output, what is left in the folder and the tool's id.
            return worker.returncode, output, sorted(os.listdir(folder)), tool

    # Scenario: a stop during staging ends the running tool, removes staged files and exits with the STOPPED status, quickly. A failure means leftovers, a runaway tool, or a slow stop.
    def test_stop_ends_tools_and_removes_staged_files(self):
        # Note the start time with a clock that cannot jump.
        started = time.monotonic()
        # Run the staging scenario.
        status, output, left, tool = self.stop_worker('staging')
        # The worker must report stopped and leave nothing in the folder.
        self.assertEqual((status, left), (job_control.STOPPED, []))
        # The stop must take under 15 seconds (the tool sleeps 30).
        self.assertLess(time.monotonic() - started, 15)
        # The worker must not have run to the end.
        self.assertNotIn('finished', output)
        # The tool's process must be gone, so looking it up fails.
        with self.assertRaises(ProcessLookupError):
            # Signal 0 only tests whether the process exists.
            os.kill(tool, 0)

    # Scenario: a stop that arrives while the result is being published is held until publishing is done, so the output exists and the job exits normally. A failure means a half-published or missing output.
    def test_stop_during_publication_lets_the_job_finish(self):
        # Run the publishing scenario.
        status, output, left, _ = self.stop_worker('publishing')
        # Normal exit and the output file present.
        self.assertEqual((status, left), (0, ['output']))
        # The worker ran to the end.
        self.assertIn('finished', output)

    # Scenario: a stop that arrives after the worker has reported completion must not turn success into a failure. A failure means finished jobs report as stopped.
    def test_a_late_stop_cannot_kill_a_finished_worker(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Start the worker in 'late' mode.
            worker = subprocess.Popen((sys.executable, '-B', '-c', WORKER, str(SOURCE / 'engine'), folder, 'late'),
                                      stdout=subprocess.PIPE, text=True)
            # Wait until the worker has printed that it reported completion.
            while worker.stdout.readline().strip() != 'reported':
                # Nothing to do while waiting.
                pass
            # Send the stop after completion was reported.
            worker.send_signal(signal.SIGTERM)
            # Wait for the worker to end.
            worker.communicate(timeout=20)
            # It must still exit with success.
            self.assertEqual(worker.returncode, 0)

    # Scenario: a stop that arrives during a protected step is held and then applied, so the worker stops without printing 'not stopped' and leaves nothing. A failure means a protected step is interrupted or the stop is lost.
    def test_stop_held_during_a_staging_move_applies_afterwards(self):
        # Run the private scenario.
        status, output, left, _ = self.stop_worker('private')
        # Stopped, with an empty folder.
        self.assertEqual((status, left), (job_control.STOPPED, []))
        # The worker must not have gone on past the protected step.
        self.assertNotIn('not stopped', output)

    # Scenario: the staging context removes its folder even when the job is cancelled. A failure means half-built folders stay behind.
    def test_staging_folders_are_removed_however_the_job_ends(self):
        # Clear any stop state left by earlier tests.
        job_control.reset()
        # A scratch parent folder.
        with tempfile.TemporaryDirectory() as folder:
            # The cancel must come out of the staging block.
            with self.assertRaises(job_control.Cancelled):
                # Create a staging folder named with the .meedya-join- prefix.
                with job_control.staging('.meedya-join-', folder) as stage:
                    # It exists while the block runs.
                    self.assertTrue(os.path.isdir(stage))
                    # Simulate a stop request.
                    raise job_control.Cancelled()
            # After the block the staging folder is gone.
            self.assertEqual(os.listdir(folder), [])

    # Scenario: committing a replacement of the original marks the job as published. A failure means a stop could arrive after the original has already changed.
    def test_replacing_the_original_counts_as_published(self):
        # Start from a clean state.
        job_control.reset()
        # Nothing is published yet.
        self.assertFalse(job_control.published())
        # Record that the original was replaced.
        job_control.commit()
        # Now it counts as published.
        self.assertTrue(job_control.published())
        # Leave a clean state for other tests.
        job_control.reset()


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
