# Working folders left by a job that could not clean up are found; only plain copies are cleared by themselves
# (#315, D-147).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files in scratch folders, a worker killed with SIGKILL, and a stand-in for the Trash: the real Trash is
never used. HOME and TMPDIR must be scratch folders when this runs (the record of folders in progress is in HOME)."""
# io.StringIO captures printed output so the test can read what the worker printed.
import io
# json parses the MEEDYA_LEFTOVERS= report line and writes marker files.
import json
# os: file times (utime) and hard links.
import os
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# re: pattern matching over the source files.
import re
# signal: sends SIGKILL, SIGTERM and SIGHUP to a worker process.
import signal
# subprocess: starts the stand-in worker as a separate process.
import subprocess
# sys: interpreter path and import search path.
import sys
# tempfile: scratch folders.
import tempfile
# time: file ages and the current time.
import time
# unittest: the standard test framework.
import unittest
# patch replaces functions or streams with stand-ins for the length of a with-block.
from unittest.mock import patch

# Folder of the app's Python sources.
SRC = Path(__file__).resolve().parents[1] / 'src'
# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(SRC / 'engine'))
# Marks and sweeps working folders, and records folders in progress.
import job_control
# Finds, describes and trashes leftover working folders (the module under test).
import leftovers
# Library module, used for publish_file.
import library_metadata as library
# The main worker module.
import remux_helper as worker

# Source of a small stand-in worker, run in its own process. It creates a marked working folder (its kind prefix,
# parent folder and "holds" value come from the command line), writes a 100 KB file, prints the folder path, then
# sleeps so the test can inspect or kill it. When holds is not 'copies' it also marks the folder as holding
# something precious. This is a string and must not contain comments.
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


# Shared setup for the leftovers tests: a scratch folder, a record of what the app said, and helpers to start and
# kill a stand-in worker and to run the tidy-up.
class Base(unittest.TestCase):
    # Create a scratch folder (removed after each test) and an empty list of messages.
    def setUp(self):
        # Scratch folder object that cleans itself up.
        held = tempfile.TemporaryDirectory()
        # Register the cleanup so it runs even if the test fails.
        self.addCleanup(held.cleanup)
        # Resolved path (symlinks removed) so comparisons with recorded paths match.
        self.folder = Path(held.name).resolve()
        # Messages the tidy-up says to the user.
        self.said = []

    # Start the stand-in worker. prefix: the working-folder kind; holds: what it claims to hold ('copies' by
    # default). Returns (process, path of its working folder). The process is killed at the end of the test.
    def worker(self, prefix='.meedya-join-', holds='copies'):
        # Run python with -B (no bytecode files) on the HOLDER source, capturing its output.
        process = subprocess.Popen([sys.executable, '-B', '-c', HOLDER, str(SRC / 'engine'), prefix, str(self.folder), holds],
                                   stdout=subprocess.PIPE, text=True)
        # Always kill, reap and close the process afterwards so no test process is left running.
        self.addCleanup(lambda: (process.kill(), process.wait(), process.stdout.close()))
        # The worker's first output line is its working folder path.
        return process, Path(process.stdout.readline().strip())

    # Kill a worker with SIGKILL, which cannot be caught, so it has no chance to clean up (the case under test).
    def kill(self, process):
        # Send the kill signal.
        process.send_signal(signal.SIGKILL)
        # Wait up to 30 seconds for it to be gone.
        process.wait(timeout=30)

    # Run the tidy-up on the scratch folder and return the list of leftovers it offered (not cleared) to the app.
    def tidy(self):
        # Capture what is printed; the app reads the MEEDYA_LEFTOVERS= line from stdout.
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the tidy-up; messages go to self.said.
            leftovers.tidy(self.folder, self.said.append)
        # Parse every report line: the part after the first '=' is a JSON list, flattened into one list.
        return [item for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_LEFTOVERS=')
                for item in json.loads(line.split('=', 1)[1])]


# Protects the handling of workers that were killed: a running job's folder must never be touched, and a dead job's
# plain copies must be cleared while anything that might be an original or a finished result is only offered.
class Killed(Base):
    # Scenario: a running worker, then the same worker killed. A failure means a live job's folder is touched (data
    # loss), age alone clears it, or a dead job's copies are not cleared.
    def test_a_running_jobs_folder_is_never_touched_and_a_killed_jobs_copies_are_cleared(self):
        # Start the worker and get its working folder.
        process, staging = self.worker()
        # While it runs, nothing is offered or cleared.
        self.assertEqual(self.tidy(), [])
        # Its file is still there.
        self.assertTrue((staging / 'copy.mkv').exists())
        # The description marks the folder as in use.
        self.assertTrue(leftovers.describe(staging)['inUse'])
        # Trashing a running job's folder must be refused (self.fail would flag any attempt to really trash).
        with self.assertRaisesRegex(ValueError, 'running job'):
            leftovers.move_to_trash(staging, self.fail)
        # Age alone is never enough: a folder days old stays while its job runs.
        then = time.time() - 10 * 86400
        # Make the folder look ten days old.
        os.utime(staging, (then, then))
        # Run the age-based sweep.
        job_control.sweep_staging('.meedya-join-', self.folder)
        # The folder must have survived.
        self.assertTrue(staging.exists())
        # Now kill the worker without warning.
        self.kill(process)
        # The folder was recorded as in progress, so it is still remembered.
        self.assertIn(str(staging), job_control.recorded())
        # It held only copies, so tidy clears it and offers nothing.
        self.assertEqual(self.tidy(), [])
        # The folder is gone.
        self.assertFalse(staging.exists())
        # The user was told it held only copies.
        self.assertIn('It held only copies', ' '.join(self.said))
        # And the record of it was dropped.
        self.assertNotIn(str(staging), job_control.recorded())

    # Scenario: killed workers whose folders may hold an original or a finished file. A failure means such a folder
    # is deleted automatically (data loss) or the offer lacks the details the app shows, or Trash handling is wrong.
    def test_a_folder_that_may_hold_more_than_copies_is_only_offered(self):
        # Both kinds of precious content.
        for holds in (job_control.ORIGINAL, job_control.FINISHED):
            # One sub-result per kind.
            with self.subTest(holds):
                # Start a metadata-save worker claiming that content.
                process, staging = self.worker('.meedya-metadata-', holds)
                # Kill it.
                self.kill(process)
                # What tidy offers instead of clearing.
                offered = self.tidy()
                # Exactly this folder is offered.
                self.assertEqual([item['path'] for item in offered], [str(staging)])
                # The offer says which job, what it holds, and that it is not in use.
                self.assertEqual((offered[0]['job'], offered[0]['holds'], offered[0]['inUse']), ('Metadata save', holds, False))
                # The size reported covers the 100 KB file.
                self.assertGreaterEqual(offered[0]['bytes'], 100000)
                # Nothing was deleted.
                self.assertTrue((staging / 'copy.mkv').exists())
                # A stand-in Trash folder; the real Trash is never used.
                trash = self.folder / f'trash-{len(self.said)}'
                # Create it.
                trash.mkdir()
                # "Trash" by renaming into the stand-in folder.
                leftovers.move_to_trash(staging, lambda path: path.rename(trash / path.name))
                # The files are now inside the stand-in Trash.
                self.assertTrue((trash / staging.name / 'copy.mkv').exists())

    # Scenario: a recorded folder exists when the app starts. A failure means the start-up scan misses folders left
    # by a crash in an earlier session.
    def test_the_app_finds_recorded_folders_when_it_starts(self):
        # Start a worker whose folder may hold a finished file.
        process, staging = self.worker('.meedya-copy-', job_control.FINISHED)
        # Kill it, leaving the folder behind.
        self.kill(process)
        # Capture what the start-up check prints.
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the check as the app does at launch.
            leftovers.at_start(self.said.append)
        # The folder is reported.
        self.assertIn(str(staging), printed.getvalue())
        # And not deleted.
        self.assertTrue(staging.exists())

    # Scenario: send SIGTERM and SIGHUP (what Stop and a closing terminal send). A failure means a stopped worker
    # leaves its folder behind.
    def test_a_terminated_worker_cleans_up_as_stop_does(self):
        # Both polite stop signals.
        for number in (signal.SIGTERM, signal.SIGHUP):
            # A fresh worker for each signal.
            process, staging = self.worker()
            # Ask it to stop.
            process.send_signal(number)
            # Wait for it to exit.
            process.wait(timeout=60)
            # Its folder must be gone; the signal number names the failure.
            self.assertFalse(staging.exists(), number)


# Protects the safety rules: links, folders that are not ours and markers copied from elsewhere are never cleared or
# trashed, and a folder is marked as holding the right thing during publishing and replacement.
class Careful(Base):
    # Scenario: a symbolic link, a foreign folder, a folder with a borrowed marker and a marker that is a link, all
    # ten days old. A failure means one of them is cleared or trashed (possible data loss), or the offer list is wrong.
    def test_links_foreign_folders_and_borrowed_markers_are_left_alone(self):
        # A folder outside the working area, with a file that must survive.
        outside = self.folder / 'outside'
        # Create it.
        outside.mkdir()
        # The file whose survival is checked.
        (outside / 'precious.mkv').write_bytes(b'keep')
        # The folder in which working folders would live.
        parent = self.folder / 'saves'
        # Create it.
        parent.mkdir()
        # A working-folder name that is a symbolic link pointing outside.
        (parent / '.meedya-join-link').symlink_to(outside)
        # A hidden folder that belongs to some other program.
        foreign = parent / '.somebody-elses-folder'
        # Create it.
        foreign.mkdir()
        # A folder with our name pattern...
        borrowed = parent / '.meedya-join-borrowed'
        # Create it.
        borrowed.mkdir()
        # ...whose marker names a different folder, so the marker was copied, not made for this folder.
        (borrowed / job_control.MARKER).write_text(json.dumps(
            {'app': 'MeedyaMuxer', 'name': '.meedya-join-other', 'holds': job_control.COPIES}))
        # A folder whose marker file is itself a symbolic link.
        linked = parent / '.meedya-join-linkedmarker'
        # Create it.
        linked.mkdir()
        # Point the marker link at the borrowed marker.
        (linked / job_control.MARKER).symlink_to(borrowed / job_control.MARKER)
        # Ten days ago, old enough for any age rule.
        then = time.time() - 10 * 86400
        # Age these three folders.
        for path in (foreign, borrowed, linked):
            # Set both access and modification time to ten days ago.
            os.utime(path, (then, then))
        # Run the tidy-up with output captured.
        with patch('sys.stdout', new_callable=io.StringIO):
            leftovers.tidy(parent, self.said.append)
        # Nothing without a marker of its own is cleared; it is only offered.
        self.assertTrue(all(path.exists() for path in (foreign, borrowed, linked, outside / 'precious.mkv')))
        # Only the two folders with our name pattern are offered (not the link or the foreign folder).
        self.assertEqual([item['name'] for item in leftovers.in_folder(parent)],
                         ['.meedya-join-borrowed', '.meedya-join-linkedmarker'])
        # Trashing the link, the foreign folder or the outside folder must be refused.
        for path in (parent / '.meedya-join-link', foreign, outside):
            # The error says it is not one of the app's folders.
            with self.assertRaisesRegex(ValueError, 'not one of'):
                leftovers.move_to_trash(path, self.fail)

    # Scenario: an old-style folder name with no marker. A failure means the app starts judging folders it cannot
    # identify.
    def test_a_young_folder_without_a_marker_is_not_judged(self):
        # Create a folder with an old build's naming style and no marker.
        (self.folder / '.meedya-remux-old-build').mkdir()
        # It must not be listed.
        self.assertEqual(leftovers.in_folder(self.folder), [])

    # Scenario: publish a finished file by hard link and watch the folder's marker at that moment. A failure means
    # the folder is not marked as holding a finished result while it is being published, so a crash then could
    # lose the result.
    def test_a_publication_marks_its_folder_until_it_is_done(self):
        # Where the file will be published.
        destination = self.folder / 'out.mkv'
        # The marker values seen at each link call.
        seen = []
        # Keep the real os.link so the wrapper can still call it.
        real = os.link

        # Wrapper for os.link: record the marker, then do the real link.
        def link(source, target):
            # Read the marker in the source file's folder at the moment of linking.
            seen.append(job_control.read_marker(os.path.dirname(source))['holds'])
            # Perform the real link.
            return real(source, target)

        # Make a marked working folder.
        with job_control.staging('.meedya-join-', self.folder) as folder:
            # Put the finished file in it.
            Path(folder, 'out.mkv').write_bytes(b'done')
            # Swap os.link for the recording wrapper.
            with patch.object(os, 'link', link):
                # Publish the file to its destination.
                library.publish_file(Path(folder, 'out.mkv'), destination)
            # Afterwards the folder is back to holding only copies.
            self.assertEqual(job_control.read_marker(folder)['holds'], job_control.COPIES)
        # During publishing it held a finished file.
        self.assertEqual(seen, [job_control.FINISHED])

    # Scenario: replacing an original fails part-way. A failure means the folder is no longer marked as holding the
    # original, so tidy-up might delete the only good copy.
    def test_a_replacement_that_fails_leaves_the_folder_marked(self):
        # Make a marked working folder for a metadata save.
        with job_control.staging('.meedya-metadata-', self.folder) as folder:
            # Make trashing the original fail.
            with patch.object(worker, 'trash_original', side_effect=RuntimeError('no')):
                # The failure must propagate.
                with self.assertRaises(RuntimeError):
                    worker.trash_original_and_publish(Path(folder, 'edited'), self.folder / 'source', ())
            # The folder must still say it holds the original.
            self.assertEqual(job_control.read_marker(folder)['holds'], job_control.ORIGINAL)


# Protects the single list of working-folder kinds: every folder the worker makes goes through job_control.staging,
# so every folder is marked. Also protects the app's offer and quit wording. A failure means an unmarked folder could
# be created or the app lost its Keep, Trash or Stop and Quit choices.
class OneList(unittest.TestCase):
    # Scenario: try an unlisted kind, then scan the sources. A failure means a new kind was made without being
    # listed, a temporary folder beside the owner's file bypasses marking, or fewer than 13 kinds are in use.
    def test_no_working_folder_can_be_made_outside_the_list(self):
        # An unlisted prefix must be refused with ValueError (the with-statement holds two context managers).
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, 'not a listed kind'):
            # Entering staging raises before the body runs.
            with job_control.staging('.meedya-new-kind-', folder):
                # Never reached.
                pass
        # Kinds used by the sources.
        used = set()
        # Look at every Python source file.
        for path in (SRC / 'engine').glob('*.py'):
            # File text.
            text = path.read_text(encoding='utf-8')
            # Collect the prefixes passed to job_control.staging(...).
            used |= set(re.findall(r"job_control\.staging\('([^']+)'", text))
            # job_control itself defines the mechanism, so skip its own text.
            if path.name == 'job_control.py':
                continue
            # A temporary folder beside someone's file must go through job_control.staging, which marks it.
            for line in text.splitlines():
                # A TemporaryDirectory or mkdtemp with a dir= argument naming a parent folder is the forbidden pattern.
                if re.search(r'(TemporaryDirectory|mkdtemp)\([^)]*dir=[^)]*parent', line):
                    # Fail and show the file and line.
                    self.fail(f'{path.name}: {line.strip()}')
        # Every prefix used must be in the official list.
        self.assertLessEqual(used, set(job_control.KINDS))
        # And enough kinds are found to prove the scan worked.
        self.assertGreater(len(used), 12)

    # Scenario: read the Swift app source. A failure means the app no longer offers leftovers, no longer stops the
    # job on quit, or lists "Move to Trash" before the safer "Keep".
    def test_the_app_offers_and_quitting_stops_the_job(self):
        # Full text of the main app file.
        app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # Command names, the report prefix, button labels and the delayed-quit calls the app must contain.
        for needed in ('"--leftovers"', '"--leftover-trash"', 'MEEDYA_LEFTOVERS=', '"Keep"', '"Move to Trash"',
                       '"Stop and Quit"', '.terminateLater', 'reply(toApplicationShouldTerminate: true)'):
            # Each must be present.
            self.assertIn(needed, app)
        # The text of the offer function, from its start to the next function.
        offer = app[app.index('private func offerLeftoversSoon'):app.index('func findLeftovers')]
        # "Keep" must be listed before "Move to Trash" (the safe choice comes first).
        self.assertLess(offer.index('"Keep"'), offer.index('"Move to Trash"'))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
