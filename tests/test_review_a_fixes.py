# Fixes from the review of the worker (D-141 to D-152): a stop during a metadata save, and the small things around it.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files in scratch folders. The real Trash is never used (it is replaced by a folder). HOME and TMPDIR must be
scratch folders when this runs."""
# io.StringIO captures what the worker prints.
import io
# os.kill, os.getpid and os.utime are used below.
import os
# Path builds file paths portably.
from pathlib import Path
# shutil.move moves files across folders.
import shutil
# signal lets a test send itself SIGTERM, the stop request.
import signal
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives scratch folders deleted afterwards.
import tempfile
# time.time gives the clock used to fake an old folder.
import time
# unittest is the standard test framework.
import unittest
# patch swaps real functions for stand-ins inside a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module under test: stop handling, staging folders and their markers.
import job_control
# Module under test: progress fractions and working-folder sizes.
import job_progress
# Worker module under test.
import remux_helper as worker
# Shared fixtures: READY (tools present), make (build a clip) and sections_joined (run a join).
from test_exact_sections import READY, make, sections_joined


# Protects decisions D-141 to D-152: when a metadata save replaces a file and a Stop or logout (SIGTERM) arrives, the
# user must never lose the original or the edited copy. The real Trash is replaced by a folder so no real file moves.
class StopDuringReplacement(unittest.TestCase):
    # Runs before every test: builds a fake library folder with an original file, a fake trash and stop handling on.
    def setUp(self):
        # Scratch folder owner.
        held = tempfile.TemporaryDirectory()
        # Delete it after the test.
        self.addCleanup(held.cleanup)
        # Resolved (symlink-free) path of the scratch folder.
        self.base = Path(held.name).resolve()
        # The fake Trash folder.
        self.trash = self.base / 'trash'
        # Create it.
        self.trash.mkdir()
        # The file being replaced: folder/movie.mkv.
        self.source = self.base / 'folder' / 'movie.mkv'
        # Create its folder.
        self.source.parent.mkdir()
        # Fill the original with a recognisable 8000 bytes.
        self.source.write_bytes(b'ORIGINAL' * 1000)
        # Turn on the worker's stop handling (signal handlers) as in a real run.
        job_control.enable()
        # Undo that after the test.
        self.addCleanup(job_control.reset)
        # Restore the default SIGTERM action so the test runner is not left with the worker's handler.
        self.addCleanup(lambda: signal.signal(signal.SIGTERM, signal.SIG_DFL))

    # Test helper. Returns a stand-in for trash_original that moves the file into the fake trash and, when stop=True,
    # sends SIGTERM to the process straight afterwards, simulating the Stop arriving between trash and publish.
    def fake_trash(self, stop=False):
        # The stand-in with the same signature as the real function.
        def trash(source, revision):
            # Where the original will go in the fake trash.
            destination = self.trash / source.name
            # Move the original there.
            shutil.move(str(source), str(destination))
            # Only simulate the stop when asked.
            if stop:
                # Send SIGTERM to ourselves.
                os.kill(os.getpid(), signal.SIGTERM)   # the Stop or the logout arrives now
            # Return where the file went, as the real function does.
            return destination
        # Give the stand-in to the caller.
        return trash

    # Test helper. Does what a metadata save does: stages an edited copy in a working folder and calls the real
    # trash_original_and_publish to swap it in.
    def replace(self):
        # Create a marked working folder next to the source; it is removed on exit unless it must be kept.
        with job_control.staging('.meedya-metadata-', self.source.parent) as folder:
            # Sub-folder holding the edited file.
            staged = Path(folder) / 'edited'
            # Create it.
            staged.mkdir()
            # Write the edited content (6000 bytes of 'EDITED').
            (staged / self.source.name).write_bytes(b'EDITED' * 1000)
            # Run the real swap: trash the original, publish the edited copy.
            worker.trash_original_and_publish(staged / self.source.name, self.source, None)

    # Scenario: SIGTERM arrives right after the original is trashed. Expectation: the swap still finishes: the source path
    # holds the edited bytes, the trash holds the original, and nothing else is in the folder. A failure means a Stop could
    # leave the user with no file at the original path.
    def test_a_stop_between_the_trash_and_the_new_file_loses_nothing(self):
        # Use the stopping fake trash and silence stdout.
        with patch.object(worker, 'trash_original', self.fake_trash(stop=True)), patch('sys.stdout', new_callable=io.StringIO):
            # Run the swap.
            self.replace()
        # The edited file is in place.
        self.assertEqual(self.source.read_bytes(), b'EDITED' * 1000)
        # The original is safe in the trash.
        self.assertEqual((self.trash / 'movie.mkv').read_bytes(), b'ORIGINAL' * 1000)
        # No staging folder or stray file remains beside it.
        self.assertEqual([p.name for p in self.source.parent.iterdir()], ['movie.mkv'])

    # Scenario: the original is trashed and then publishing fails with OSError 5 ('no room'). Expectation: RuntimeError is
    # raised, the working folder is kept with the checked edited copy and its marker says it holds the ORIGINAL kind.
    # A failure means a full disk could destroy the only edited copy.
    def test_a_failure_with_the_original_in_the_trash_keeps_the_checked_copy(self):
        # Unused stand-in that would raise OSError; kept from an earlier draft.
        def refuse(staged, destination):
            # Raise the error.
            raise OSError(5, 'no room')
        # Unused here: the real publish function.
        real = worker.library.publish_file
        # Unused here.
        calls = []

        # The stand-in publish that always fails.
        def publish(staged, destination):
            # Record the attempt.
            calls.append(destination)
            # Fail like a full disk.
            raise OSError(5, 'no room')
        # Trash works, publishing fails, stdout is silenced. Above the statement because the with-line continues with a backslash.
        with patch.object(worker, 'trash_original', self.fake_trash()), patch.object(worker.library, 'publish_file', publish), \
                patch('sys.stdout', new_callable=io.StringIO):
            # The failure must surface as RuntimeError.
            with self.assertRaises(RuntimeError):
                # Run the swap.
                self.replace()
        # Find working folders left behind.
        kept = [p for p in self.source.parent.iterdir() if p.name.startswith('.meedya-metadata-')]
        # Exactly one is kept.
        self.assertEqual(len(kept), 1, 'the folder with the checked copy is kept')
        # It still holds the edited copy intact.
        self.assertEqual((kept[0] / 'edited' / 'movie.mkv').read_bytes(), b'EDITED' * 1000)
        # Its marker says it holds the ORIGINAL, so a later sweep will not delete it.
        self.assertEqual(job_control.read_marker(str(kept[0]))['holds'], job_control.ORIGINAL)

    # Scenario: the first publish raises KeyboardInterrupt (Ctrl-C), the second would work. Expectation: the original is put
    # back at the source path. A failure means an interrupt leaves the user without their file.
    def test_an_interrupt_puts_the_original_back_when_nothing_was_published(self):
        # Count publish attempts.
        calls = []
        # Keep the real publish function for the second call.
        real = worker.library.publish_file

        # Stand-in: first call interrupts, later calls do the real work.
        def publish(staged, destination):
            # Record the attempt.
            calls.append(destination)
            # Only the first attempt is interrupted.
            if len(calls) == 1:
                # Simulate Ctrl-C.
                raise KeyboardInterrupt()
            # Later attempts really publish (this is how the put-back works).
            return real(staged, destination)
        # Fake trash, interrupting publish.
        with patch.object(worker, 'trash_original', self.fake_trash()), patch.object(worker.library, 'publish_file', publish):
            # The interrupt must still reach the caller.
            with self.assertRaises(KeyboardInterrupt):
                # Run the swap.
                self.replace()
        # The original is back in place.
        self.assertEqual(self.source.read_bytes(), b'ORIGINAL' * 1000)

    # Scenario: reads remux_helper.py and library_metadata.py as text. Expectation: the replace function uses
    # job_control.unstoppable() and commit(), the join publish is inside an unstoppable block and the metadata folder is
    # created inside one. A failure means a code change removed a stop guard. It pins source text, so edits can break it.
    def test_every_replacement_and_publication_is_protected_in_a_mode_that_can_be_stopped(self):
        # Read the worker's own source.
        text = (Path(worker.__file__)).read_text(encoding='utf-8')
        # Cut out the source between the two function definitions.
        body = text[text.index('def trash_original_and_publish'):text.index('def _trash_original_and_publish')]
        # The guard must be present.
        self.assertIn('job_control.unstoppable()', body)
        # The commit point must be present.
        self.assertIn('job_control.commit()', body)
        # Comment lines may sit between the guard and the publish call (the comment sweep adds them).
        # Regex is needed for the multi-line pattern below.
        import re
        # Match the unstoppable block directly followed (comments allowed) by the publish call.
        join = re.search(r'with job_control\.unstoppable\(\):\n(?:\s*#[^\n]*\n)*\s*library\.publish_file\(output, destination\)', text)
        # The pattern was found.
        self.assertTrue(join)
        # Read library_metadata.py source.
        library = (Path(worker.__file__).parent / 'library_metadata.py').read_text(encoding='utf-8')
        # Folder creation is guarded too.
        self.assertIn('with job_control.unstoppable():\n            output.mkdir()', library)


# Protects small review fixes: staging sweeps, working-folder size counting, progress fractions.
class Small(unittest.TestCase):
    # Scenario: an old folder with no marker, then an old folder marked as holding only copies. Expectation: age alone
    # never deletes (0 swept, still there); a marked, unused copies folder is removed (1). A failure means either a user's
    # files are deleted by age or leftover copies pile up.
    def test_nothing_is_swept_by_age_alone(self):
        # Scratch parent folder.
        with tempfile.TemporaryDirectory() as parent:
            # Rebind to a Path.
            parent = Path(parent)
            # An unmarked old-looking folder.
            old = parent / '.meedya-chapters-old'
            # Create it.
            old.mkdir()
            # Put a file in it.
            (old / 'f').write_text('x')
            # A time nine days ago (86400 seconds per day).
            then = time.time() - 9 * 86400
            # Set its access and modify times to then.
            os.utime(old, (then, then))
            # Sweep removes nothing.
            self.assertEqual(job_control.sweep_staging('.meedya-chapters-', parent), 0)
            # It is still there.
            self.assertTrue(old.exists())
            # A folder the app marked as holding only copies, that no process uses, is cleared.
            # A folder the app marked as copies only.
            marked = parent / '.chap-marked'
            # Create it.
            marked.mkdir()
            # Write its marker: owned by the app, pid 0 (no process), holds COPIES.
            job_control._write_marker(str(marked), {'app': 'MeedyaMuxer', 'name': marked.name, 'kind': '.chap-',
                                                    'pid': 0, 'started': '', 'holds': job_control.COPIES})
            # Make it old too.
            os.utime(marked, (then, then))
            # One folder is swept.
            self.assertEqual(job_control.sweep_staging('.chap-', parent), 1)
            # It is gone.
            self.assertFalse(marked.exists())

    # Scenario: size_of on a symlink to a big folder, and staged() counting with another process's folder present.
    # Expectation: the link counts as under 1000 bytes, the real folder over 99999; our own folder is counted without
    # following its inner link and the other process's folder is left out (total 5000 to 20000). A failure means progress is
    # measured wrongly or the size walk escapes into other folders.
    def test_the_size_of_a_working_folder_never_follows_a_link_and_counts_only_its_own(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as held:
            # Path form.
            base = Path(held)
            # A folder outside the working area.
            outside = base / 'outside'
            # Create it.
            outside.mkdir()
            # Give it 100000 bytes.
            (outside / 'big').write_bytes(b'x' * 100000)
            # A symbolic link pointing at it.
            (base / 'link').symlink_to(outside)
            # The link is not followed.
            self.assertLess(job_progress.size_of(str(base / 'link')), 1000)
            # The real folder counts fully.
            self.assertGreater(job_progress.size_of(str(outside)), 99999)
            # Our own staging folder.
            with job_control.staging('.meedya-copy-', base) as mine:
                # 5000 bytes of our own data.
                Path(mine, 'part').write_bytes(b'y' * 5000)
                # A link inside our folder to the big folder; it must not be followed.
                (Path(mine) / 'inner-link').symlink_to(outside)
                # Another process's staging folder with the same prefix.
                other = base / '.meedya-copy-other'
                # Create it.
                other.mkdir()
                # 70000 bytes that must not count.
                (other / 'part').write_bytes(b'z' * 70000)
                # Mark it as owned by another live process (our pid + 1).
                job_control._write_marker(str(other), {'app': 'MeedyaMuxer', 'name': other.name, 'kind': '.meedya-copy-',
                                                       'pid': os.getpid() + 1, 'started': '', 'holds': job_control.COPIES})
                # Ask for the staged size under the prefix.
                measured = job_progress.staged(str(base), '.meedya-copy-')()
                # Only our 5000 bytes (plus small overhead) count.
                self.assertTrue(5000 <= measured < 20000, measured)

    # Scenario: report(0.7) with no tracker, then two reports under a tracker. Expectation: first prints
    # 'MEEDYA_PROGRESS=0.700'; under the tracker the printed fractions never go backwards and end at 0.6; the worker source
    # no longer contains the old lambda print. A failure means the progress bar jumps backwards or doubles.
    def test_one_fraction_is_printed_for_a_part_that_reports_the_whole(self):
        # Capture output.
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Report 70 percent.
            job_progress.report(0.7)
            # Exactly one formatted line.
            self.assertEqual(printed.getvalue(), 'MEEDYA_PROGRESS=0.700\n')
        # Collect tracker output.
        lines = []
        # A tracker with one 100-unit write step called 'a'.
        tracker = job_progress.Tracker([('a', 'Copying', 'write', 100)], lines.append, lambda: 0.0)
        # Enter that step.
        tracker.step('a')
        # Make the tracker the active one.
        with patch.object(job_progress, 'current', tracker):
            # Report 60 percent.
            job_progress.report(0.6)
            # A lower value must not make the bar go back.
            job_progress.report(0.3)
        # Pull out the numbers from the progress lines.
        fractions = [float(line.split('=')[1]) for line in lines if line.startswith('MEEDYA_PROGRESS=')]
        # Never decreasing.
        self.assertEqual(fractions, sorted(fractions))
        # Ends at the highest.
        self.assertEqual(fractions[-1], 0.6)
        # Read worker source as text.
        source = Path(worker.__file__).read_text(encoding='utf-8')
        # The old direct-print callback is gone.
        self.assertNotIn("lambda value: print(f'MEEDYA_PROGRESS=", source)


# Protects the keyframe-start approval flow: skipped without FFmpeg with x265 and mkvmerge.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
# Protects the rule that a join start the person already approved at the key picture is used directly, with no failed first
# attempt and no re-compress warnings.
class ApprovedStart(unittest.TestCase):
    # Scenario: join two clips, the second starting at frame 33 with method keyframe and approvedKeyframe set.
    # Expectation: the report says 'started at the keyframe' and 'as you approved' and contains no failure or re-compress words.
    # A failure means the user is warned about or put through a retry they already approved.
    def test_a_start_the_person_approved_at_the_keyframe_is_not_tried_the_other_way_first(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as held:
            # Resolved path.
            folder = Path(held).resolve()
            # Two generated clips named 0.mp4 and 1.mp4.
            clips = [make(folder / f'{n}.mp4', n) for n in (0, 1)]
            # Per-clip trims: the first untouched; the second starts at frame 33 at the keyframe, approved.
            trims = [{'unit': 'frames'}, {'unit': 'frames', 'start': '33', 'method': 'keyframe', 'approvedKeyframe': '1'}]
            # Run the join to MKV and collect the report text.
            text = sections_joined([(clip, None, None) for clip in clips], folder / 'joined.mkv', {'trims': trims})
            # Report says where it started.
            self.assertIn('started at the keyframe', text)
            # Report says it used the approval.
            self.assertIn('as you approved', text)
            # None of these alarming words may appear.
            for word in ('FAILED', 'WARNING', 'Joining again', 're-compress'):
                # Check each.
                self.assertNotIn(word, text)
            # The retry path was not taken.
            self.assertNotIn('the re-compressed pictures match', text)


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
