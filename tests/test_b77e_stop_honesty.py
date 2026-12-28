# A stop that waited for the last step must not say "Nothing was saved" when a finished result exists (build 77, package E).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The working-folder wording follows the original: it is marked as moved to the Trash and back, and the stop message names a
finished package that was already in place. No media files are needed; the packager and the Trash helper are stood in for."""
# sys sets the import path; tempfile makes scratch folders; unittest is the framework; Path builds paths.
import sys
import tempfile
import unittest
from pathlib import Path
# patch replaces functions for one test.
from unittest.mock import patch

# Put src/ and tests/ on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_control  # noqa: E402
import remux_helper as worker  # noqa: E402
import test_metadata_editor as editor  # noqa: E402


# Protects the wording of a carried-out stop. Failure means a person is told nothing was saved when a finished package exists, or that the message names a package that is not there.
class StopMessageTests(unittest.TestCase):
    # A clean stop state before and after every test.
    def setUp(self):
        # Start clean.
        job_control.reset()
        # And leave clean.
        self.addCleanup(job_control.reset)

    # Scenario: nothing was saved. The old wording stays.
    def test_the_message_keeps_its_wording_when_nothing_was_saved(self):
        self.assertEqual(worker.stopped_message(), 'Stopped at your request. Nothing was saved.')

    # Scenario: a finished package was recorded. The message names it and does not say nothing was saved.
    def test_the_message_names_a_finished_package(self):
        # Record a result.
        job_control.note_saved('/tmp/x - library package')
        # The words.
        message = worker.stopped_message()
        # It says what exists.
        self.assertIn('/tmp/x - library package', message)
        # And does not deny it.
        self.assertNotIn('Nothing was saved', message)

    # Scenario: reset forgets the record, so a second job in the same process starts clean.
    def test_reset_forgets_the_saved_package(self):
        # Record, then reset.
        job_control.note_saved('/tmp/y')
        job_control.reset()
        # Nothing is recorded.
        self.assertIsNone(job_control.saved_path())


# Protects the package save: a stop carried out as the package is put in place keeps the finished folder and records it; a stop earlier records nothing.
class PackageStopTests(editor.MetadataEditorTests):
    # Run a package-mode save whose packager makes the package folder and then the stop is carried out (or not).
    def save_with_stop(self, make_folder):
        # What the stand-in packager does: optionally make the folder, then carry out the stop.
        def package(source, output, *args, **kwargs):
            # The last step puts the folder in place.
            if make_folder:
                Path(output).mkdir()
            # The waiting stop is carried out now.
            raise job_control.Cancelled()
        # Run the real save with the stand-in packager.
        with patch.object(worker.library, 'package', side_effect=package), patch.object(worker, 'confirm_completion'):
            # The stop must come out.
            with self.assertRaises(job_control.Cancelled):
                worker.save_metadata_editor(self.source, self.record, self.document, dict(self.edits, tracks={'0': 'New'}), None, ('mkv',))

    # Scenario: the stop is carried out after the folder is in place. The folder is recorded and the message names it.
    def test_a_stop_after_the_package_is_in_place_is_reported_as_saved(self):
        # Start clean.
        job_control.reset()
        self.addCleanup(job_control.reset)
        # Stop after the folder exists.
        self.save_with_stop(True)
        # The folder is the one recorded.
        self.assertTrue(job_control.saved_path().endswith(' - library package'))
        # The message does not deny it.
        self.assertNotIn('Nothing was saved', worker.stopped_message())

    # Scenario: the stop is carried out before any folder exists. Nothing is recorded.
    def test_a_stop_before_the_package_exists_records_nothing(self):
        # Start clean.
        job_control.reset()
        self.addCleanup(job_control.reset)
        # Stop with no folder.
        self.save_with_stop(False)
        # Nothing recorded.
        self.assertIsNone(job_control.saved_path())
        # The old wording.
        self.assertEqual(worker.stopped_message(), 'Stopped at your request. Nothing was saved.')


# Protects the Trash step's marks on the working folder. Failure means the kept-folder message says the folder holds the only copy when the original is back, or does not say so when it is in the Trash.
class OriginalMarkTests(unittest.TestCase):
    # Run the private step with the Trash helper and the publish step stood in for; return the calls in order.
    def run_step(self, publish_fails):
        # Calls seen, in order.
        calls = []
        # The publish stand-in: the first call (staged file in) may fail; a later call (restore) works.
        def publish(source, target):
            calls.append('publish')
            if publish_fails and calls.count('publish') == 1:
                raise OSError('no room')
        # A scratch folder whose original path is empty after the "trash", so a restore is attempted.
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(worker, 'trash_original', side_effect=lambda *a: calls.append('trash') or Path(folder, 'trashed')), \
                patch.object(worker.library, 'publish_file', side_effect=publish), \
                patch.object(job_control, 'note_original_moved', side_effect=lambda *a: calls.append('moved')), \
                patch.object(job_control, 'note_original_in_place', side_effect=lambda *a: calls.append('in place')):
            # Run it, expecting the plain refusal when publishing fails.
            if publish_fails:
                with self.assertRaises(RuntimeError):
                    worker._trash_original_and_publish(Path(folder, 'staged'), Path(folder, 'original'), None)
            else:
                worker._trash_original_and_publish(Path(folder, 'staged'), Path(folder, 'original'), None)
        # What happened.
        return calls

    # Scenario: the save works. The original is marked as moved, and never marked back.
    def test_a_successful_replacement_marks_the_original_as_moved(self):
        self.assertEqual(self.run_step(False), ['trash', 'moved', 'publish'])

    # Scenario: publishing fails and the original is restored. It is marked moved, then back in place.
    def test_a_restored_original_is_marked_back_in_place(self):
        self.assertEqual(self.run_step(True), ['trash', 'moved', 'publish', 'publish', 'in place'])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    unittest.main()
