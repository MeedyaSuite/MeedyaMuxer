# Build 77 package H (issue #475 items d, g, h): the Stereoscopic choice is decided from the original input, the kept-folder
# message after a publish that raised is accurate, and a working folder that cannot be marked stops the replacement before
# anything is moved.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real files in scratch folders; the Trash step and the publish step are replaced by small stand-ins where a failure has to be
made on purpose. FFmpeg is needed only for the .ts case."""
# io swallows the job's printed text.
import io
# os for links and existence checks.
import os
# shutil for moving the stand-in Trash and finding ffmpeg.
import shutil
# subprocess makes the small .ts file.
import subprocess
# sys edits the import path.
import sys
# tempfile gives scratch folders.
import tempfile
# unittest is the framework.
import unittest
# Path builds file locations.
from pathlib import Path
# patch and mock replace worker functions inside with-blocks.
from unittest.mock import patch

# Put src/ on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The worker and the working-folder rules.
import job_control  # noqa: E402
import remux_helper as worker  # noqa: E402

# The path of ffmpeg, or None.
FFMPEG = shutil.which('ffmpeg')


# Protects #475 g and h: what the kept folder says after a failed publish, and the refusal to start when it cannot be marked.
class ReplaceTests(unittest.TestCase):
    # A scratch folder with a source file and a stand-in Trash.
    def setUp(self):
        # Scratch folder, removed afterwards.
        self.base = Path(tempfile.mkdtemp(prefix='meedya-b77h-'))
        # Removal at the end.
        self.addCleanup(shutil.rmtree, self.base, True)
        # The stand-in Trash.
        self.trash = self.base / 'trash'
        # Make it.
        self.trash.mkdir()
        # The file being replaced.
        self.source = self.base / 'folder' / 'movie.mkv'
        # Its folder.
        self.source.parent.mkdir()
        # Recognisable content.
        self.source.write_bytes(b'ORIGINAL' * 100)
        # Turn on stop handling as in a real run.
        job_control.enable()
        # Undo it afterwards.
        self.addCleanup(job_control.reset)
        # The lines the job said.
        self.said = []
        # Collect them instead of printing.
        patcher = patch.object(job_control, '_say', self.said.append)
        # Start it.
        patcher.start()
        # Stop it afterwards.
        self.addCleanup(patcher.stop)

    # A stand-in for trash_original that moves the file into the stand-in Trash and counts the calls.
    def fake_trash(self, calls):
        # The stand-in with the real signature.
        def trash(source, revision):
            # Count the call.
            calls.append(source)
            # Move the file.
            destination = self.trash / source.name
            # Move it.
            shutil.move(str(source), str(destination))
            # Where it went.
            return destination
        # Give it back.
        return trash

    # Make a working folder with a checked copy and run the real swap. Input: the publish stand-in. Output: (error or None,
    # the working folder's path).
    def swap(self, publish, trash_calls=None, before=None):
        # Where the folder ends up.
        found = {}
        # The error, if any.
        error = None
        # The calls list.
        trash_calls = [] if trash_calls is None else trash_calls
        # The stand-ins for the Trash and the publish step.
        with patch.object(worker, 'trash_original', self.fake_trash(trash_calls)), patch.object(worker.library, 'publish_file', publish), \
                patch('sys.stdout', new_callable=io.StringIO):
            # A failure is expected in most cases.
            try:
                # The working folder, as a metadata save makes it.
                with job_control.staging('.meedya-metadata-', self.source.parent) as folder:
                    # Remember it.
                    found['folder'] = folder
                    # Anything the case wants to do to the marker first.
                    if before:
                        # Do it.
                        before(folder)
                    # The checked copy.
                    staged = Path(folder) / 'edited.mkv'
                    # Fill it.
                    staged.write_bytes(b'EDITED' * 100)
                    # Run the real swap.
                    worker.trash_original_and_publish(staged, self.source, None)
            # Keep the error.
            except (RuntimeError, OSError) as caught:
                # Remember it.
                error = caught
        # Back to the caller.
        return error, found['folder']

    # Scenario (g), state 1: the file is put in place and the publish then raises. The checked copy is the file in place (a link),
    # so the folder holds nothing needed: it is removed, no "only copy" sentence is said, and the error says the file is in place.
    def test_published_then_raised_does_not_claim_the_only_copy(self):
        # Stand-in: really link the file in, then fail.
        def publish(staged, destination):
            # Put the file in place.
            os.link(staged, destination)
            # Then fail.
            raise OSError(5, 'late failure')
        # Run.
        error, folder = self.swap(publish)
        # The new file is in place.
        self.assertEqual(self.source.read_bytes(), b'EDITED' * 100)
        # The original is in the Trash.
        self.assertEqual((self.trash / 'movie.mkv').read_bytes(), b'ORIGINAL' * 100)
        # The error says the replacement is in place.
        self.assertIn('put in place', str(error))
        # The folder holds only a duplicate and is removed.
        self.assertFalse(os.path.isdir(folder))
        # Nothing claims it holds the only copy.
        self.assertEqual(self.said, [])

    # Scenario (g), state 1b: the file was MOVED in (the checked copy is gone) and the publish then raised. The folder is empty.
    def test_moved_then_raised_removes_the_empty_folder(self):
        # Stand-in: move the file in, then fail.
        def publish(staged, destination):
            # Move it.
            os.rename(staged, destination)
            # Then fail.
            raise OSError(5, 'late failure')
        # Run.
        error, folder = self.swap(publish)
        # The new file is in place.
        self.assertEqual(self.source.read_bytes(), b'EDITED' * 100)
        # The empty folder is gone and nothing claims an only copy.
        self.assertFalse(os.path.isdir(folder))
        # No sentence.
        self.assertEqual(self.said, [])

    # Scenario (g), state 2: the publish fails before placing anything and the original is put back. Folder removed, quiet.
    def test_nothing_placed_and_original_put_back_removes_the_folder(self):
        # Stand-in: fail at once the first time, then really publish (the put-back).
        calls = []
        # Keep the real function.
        real = worker.library.publish_file

        # The stand-in.
        def publish(staged, destination):
            # Count.
            calls.append(destination)
            # The first call fails.
            if len(calls) == 1:
                # No room.
                raise OSError(5, 'no room')
            # The put-back works.
            return real(staged, destination)
        # Run.
        error, folder = self.swap(publish)
        # The original is back.
        self.assertEqual(self.source.read_bytes(), b'ORIGINAL' * 100)
        # The error says so.
        self.assertIn('put back', str(error))
        # No folder, no sentence.
        self.assertFalse(os.path.isdir(folder))
        # Quiet.
        self.assertEqual(self.said, [])

    # Scenario (g), state 3: the publish fails, a different file has appeared at the place and the checked copy is still in
    # the folder. The original is only in the Trash, so the folder IS kept, with the strong sentence.
    def test_a_different_file_in_place_keeps_the_folder_with_the_checked_copy(self):
        # Stand-in: someone else's file appears, then the publish fails.
        def publish(staged, destination):
            # A different file.
            Path(destination).write_bytes(b'SOMEONE ELSE')
            # Then fail.
            raise OSError(17, 'exists')
        # Run.
        error, folder = self.swap(publish)
        # The folder is kept with the checked copy.
        self.assertEqual((Path(folder) / 'edited.mkv').read_bytes(), b'EDITED' * 100)
        # Its marker holds the original and says it is in the Trash.
        marker = job_control.read_marker(folder)
        # Holds the original.
        self.assertEqual(marker['holds'], job_control.ORIGINAL)
        # In the Trash.
        self.assertIs(marker.get('inTrash'), True)
        # The error says where the original is.
        self.assertIn('in Trash', str(error))
        # The sentence is said once.
        self.assertEqual(len(self.said), 1)
        # It claims the only copy, truthfully.
        self.assertIn('only copy', self.said[0])

    # Scenario (h), marker state 1: the marker cannot be rewritten at the start. Nothing is moved, the original is untouched.
    def test_a_marker_that_cannot_be_rewritten_stops_before_anything_is_moved(self):
        # Writes after the first (the folder's own) fail.
        real = job_control._write_marker
        # Count the writes.
        count = []

        # The stand-in.
        def write(path, marker):
            # The first write is the folder's creation.
            count.append(1)
            # Every later one fails.
            if len(count) > 1:
                # A drive that will not take it.
                raise OSError(30, 'read-only')
            # The creation works.
            return real(path, marker)
        # Calls to the Trash.
        trash_calls = []
        # Run with the stand-in and a publish that must never be reached.
        with patch.object(job_control, '_write_marker', write):
            # Run.
            error, folder = self.swap(lambda staged, destination: self.fail('publish reached'), trash_calls)
        # It is refused in plain words.
        self.assertIsInstance(error, RuntimeError)
        # Naming the cause.
        self.assertIn('could not be marked', str(error))
        # Nothing was moved.
        self.assertEqual(trash_calls, [])
        # The original is where it was.
        self.assertEqual(self.source.read_bytes(), b'ORIGINAL' * 100)

    # Scenario (h), marker state 2: the folder has no readable marker at all. Same refusal.
    def test_a_folder_with_no_marker_stops_before_anything_is_moved(self):
        # Remove the marker once the folder exists.
        def unmark(folder):
            # Delete it.
            os.unlink(os.path.join(folder, job_control.MARKER))
        # Calls to the Trash.
        trash_calls = []
        # Run.
        error, folder = self.swap(lambda staged, destination: self.fail('publish reached'), trash_calls, before=unmark)
        # Refused.
        self.assertIsInstance(error, RuntimeError)
        # Nothing moved.
        self.assertEqual(trash_calls, [])
        # The original is untouched.
        self.assertEqual(self.source.read_bytes(), b'ORIGINAL' * 100)

    # Scenario (h), marker state 3: the marker is fine. The swap goes ahead and the new file is saved.
    def test_a_marked_folder_goes_ahead(self):
        # Stand-in: the real publish.
        error, folder = self.swap(worker.library.publish_file)
        # No error.
        self.assertIsNone(error)
        # The new file is in place.
        self.assertEqual(self.source.read_bytes(), b'EDITED' * 100)
        # The working folder is gone.
        self.assertFalse(os.path.isdir(folder))


# Protects #475 d: a recording the job copies into a temporary MKV is judged by its ORIGINAL path, as the Queue judges it.
@unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
class TransportStreamTests(unittest.TestCase):
    # Scenario: a .ts with picture subtitles (made so by stand-ins) and a Stereoscopic choice other than Auto. The job refuses
    # it with the same reason the Queue gives for a .ts, although the temporary MKV would have accepted it.
    def test_the_job_refuses_the_choice_for_the_original_ts(self):
        # Scratch folder.
        folder = Path(tempfile.mkdtemp(prefix='meedya-b77h-ts-'))
        # Removed afterwards.
        self.addCleanup(shutil.rmtree, folder, True)
        # A tiny real transport stream.
        source = folder / 'clip.ts'
        # Make it.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=1', '-c:v', 'libx264',
                        '-f', 'mpegts', str(source)], check=True)
        # The job as the app sends it.
        job = {'source': str(source), 'destination': str(folder / 'out.mkv'), 'subtitles': True, 'aac': False,
               'audio_changes': {}, 'titles': False, 'stereoscopic': 'left_right'}
        # Failure texts.
        said = []

        # The stand-in for the copy into the temporary MKV: a real stream copy.
        def copy(src, dst, progress, data_sidecar=None, **kwargs):
            # Copy without re-encoding.
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(src), '-c', 'copy', str(dst)], check=True)
            # The job prints what this returns.
            return 'copied'
        # The stand-ins: the file is said to need the full workflow; the run log and failure report are replaced.
        with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), patch.object(worker, 'close_run_log'), \
                patch('sys.stdout', new_callable=io.StringIO), patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker.plain_copy, 'needs_full_workflow', return_value=True), \
                patch.object(worker, 'copy_plain', copy), patch.object(worker, 'keep_data_sidecar', return_value=None), \
                patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
            # The job ends by SystemExit after reporting a failure.
            try:
                # Run it.
                worker.run_native_job(job)
            # Expected.
            except SystemExit:
                # Nothing to do.
                pass
        # Refused with the .ts reason.
        self.assertEqual(len(said), 1, said)
        # In the words the Queue shows.
        self.assertIn('.ts files are copied track for track', said[0])
        # Nothing was saved.
        self.assertFalse((folder / 'out.mkv').exists())


# Run the tests when this file is run directly.
if __name__ == '__main__':
    # Start the framework.
    unittest.main()
