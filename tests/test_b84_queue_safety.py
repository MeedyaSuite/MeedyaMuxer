# Queue safety (build 84, package P5; D-315, issue #506).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for three queue-safety points, and a worker test for the MEEDYA_SAVED line.
The app is not launched here and no window is opened."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))

import remux_helper as worker  # noqa: E402
import test_metadata_editor as editor  # noqa: E402

APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
CHAPTERS = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
WORKER = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')


def block(text, start, end):
    """The text from the first `start` to the next `end` after it."""
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


# Point 1: the chapter editor's Save asks the queue at Save time.
class ChapterSaveAsksTheQueue(unittest.TestCase):
    # Scenario: Save checks the queue before anything is asked or changed. A failure means a chapter save could replace a
    # file a waiting job still needs.
    def test_save_checks_the_queue_before_asking_or_locking(self):
        save = block(CHAPTERS, 'func save() async -> Bool {', 'let atSave = document')
        check = save.index('queueClash?(source)')
        self.assertLess(check, save.index('lock('))
        self.assertLess(check, save.index('approve('))
        self.assertLess(check, save.index('NSAlert()'))
        # It says why, as an error, and saves nothing.
        shown = save[check:save.index('lock(')]
        self.assertIn('messageIsError = true', shown)
        self.assertIn('return false', shown)

    # Scenario: every tab, not only the first, asks the queue. A failure means a file opened in a second tab could be
    # replaced under a queued job.
    def test_every_tab_gets_the_target_check(self):
        self.assertEqual(CHAPTERS.count('.queueClash = target.queueClash'), 2)

    # Scenario: the app fills the check only for an in-place edit, with the shared clash rule and the plain sentence.
    def test_the_app_sets_it_for_in_place_edits_with_the_shared_rule(self):
        start = APP.index('var target = ChapterTarget(source: source, purpose: .replaceFile')
        text = APP[start:APP.index('chapterTarget = target', start)]
        self.assertIn('QueueFiles(inputs: [file], removes: [file])', text)
        self.assertIn('existing: self.queuedFiles', text)
        self.assertIn('QueueJobRules.clashMessage', text)
        # The remux-mode target never writes the file, so it does not ask.
        self.assertNotIn('queueClash', block(APP, 'purpose: .newOutput(format)', 'In-place mode'))


# Point 2: the Auro "protect tracks that cannot be checked" setting is frozen when a job is added.
class AuroSettingIsFrozen(unittest.TestCase):
    # Scenario: both job kinds record the setting when they are added. A failure means a later change in Settings alters
    # a job that is already waiting.
    def test_join_and_metadata_jobs_record_the_setting_when_added(self):
        self.assertIn('let protectsUnchecked: Bool', block(APP, 'private struct JoinSetup', '\n}\n'))
        self.assertIn('let protectsUnchecked: Bool', block(APP, 'private struct MetadataSetup', '\n}\n'))
        self.assertEqual(APP.count('protectsUnchecked: AudioSettings.protectsUnchecked'), 2)

    # Scenario: run() uses a given value in place of the setting, and the queue loop gives it.
    def test_run_takes_the_frozen_value_and_the_queue_passes_it(self):
        self.assertIn('protectUnchecked: Bool? = nil', APP)
        self.assertIn('(protectUnchecked ?? AudioSettings.protectsUnchecked) ? "1" : "0"', APP)
        self.assertIn('protectUnchecked: job.protects', APP)
        # The setting is read at no other place that starts the worker's environment.
        self.assertEqual(APP.count('environment["MEEDYA_PROTECT_UNCHECKED_AURO"]'), 1)


# Point 3: a Stop after a metadata save finished does not put the job back.
class SavedMarker(unittest.TestCase):
    # Scenario: the app trusts the line only with this run's token, and keeps the job done.
    def test_the_app_reads_the_token_line_and_does_not_put_the_job_back(self):
        self.assertIn('line.hasPrefix("MEEDYA_SAVED=\\(runToken):")', APP)
        branch = block(APP, 'lastRunStopped, job.jobKind == .metadataSave || job.jobKind == .lookupTag, let savedPath = savedByWorker', '} else if lastRunStopped {')
        self.assertIn('Stop came after it finished', branch)
        self.assertIn('state: .done', branch)
        # It is not inserted back into the waiting list.
        self.assertNotIn('pendingJobs.insert', branch)
        self.assertNotIn('restore(', branch)
        # Each run starts with nothing saved.
        self.assertIn('savedByWorker = nil', APP)

    # Scenario: the replace-in-place save announces after the new file is published, not before.
    def test_replace_mode_announces_after_the_file_is_published(self):
        save = block(WORKER, 'def save_metadata_editor(', '\n# Route inspect, local edit')
        self.assertLess(save.index('trash_original_and_publish(staged'), save.index('announce_saved(source)'))
        self.assertLess(save.index('res = write(output)'), save.index('announce_saved(output)'))


# Protects #542 item 3: the stale-Eclipsa-settings message must not overwrite a running queue's status line.
class StaleIamfStatus(unittest.TestCase):
    # Scenario: read the app source. A failure means the status line is written during a running queue again.
    def test_the_status_line_is_left_alone_while_a_queue_runs(self):
        text = block(APP, 'let staleIAMF = ready.filter', 'inspect(staleIAMF)')
        # The status is written only when no queue is running.
        self.assertIn('if !running {', text)
        self.assertLess(text.index('if !running {'), text.index('status = '))
        # The Run Log line is always written.
        self.assertIn('transcript.append("IAMF:', text)


# Protects the worker's MEEDYA_SAVED line: printed only once the package is in place, with the run's token.
class SavedMarkerFromTheWorker(editor.MetadataEditorTests):
    # Save in package mode with a stand-in packager; returns (what was printed when the folder was made, all printed).
    def save(self, fails=False, token=None, stop_after=False):
        seen = {}

        def package(source, output, *args, **kwargs):
            # What the worker had printed when the packager was running: the marker must not be there yet.
            seen['early'] = printed.getvalue()
            if fails:
                raise RuntimeError('packager failed')
            Path(output).mkdir()
            if stop_after:
                # A Stop arrives as the package is put in place.
                raise worker.job_control.Cancelled()
            return {'quality': 'SD', 'width': 1, 'height': 1}

        printed = io.StringIO()
        with patch.object(worker.library, 'package', side_effect=package), patch.object(worker, 'confirm_completion'), \
                patch.object(worker, 'RUN_TOKEN', token), contextlib.redirect_stdout(printed):
            try:
                worker.save_metadata_editor(self.source, self.record, self.document,
                                            dict(self.edits, tracks={'0': 'New'}), None, ('mkv',))
            except (RuntimeError, worker.job_control.Cancelled):
                pass
        return seen.get('early', ''), printed.getvalue()

    # Scenario: a good save. The marker follows the work and names the package; with a token it carries it.
    def test_the_marker_is_printed_after_the_package_is_in_place_with_the_token(self):
        early, everything = self.save(token='tok123')
        self.assertNotIn('MEEDYA_SAVED', early)
        lines = [line for line in everything.splitlines() if line.startswith('MEEDYA_SAVED=')]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('MEEDYA_SAVED=tok123:'))
        self.assertTrue(lines[0].endswith(' - library package'))

    # Scenario (#542 item 2): a Stop arrives after the package folder was made. The folder is the finished result, so the marker is printed.
    def test_the_marker_is_printed_when_a_stop_arrives_after_the_package_is_in_place(self):
        _, everything = self.save(token='tok123', stop_after=True)
        lines = [line for line in everything.splitlines() if line.startswith('MEEDYA_SAVED=')]
        self.assertEqual(len(lines), 1, everything)

    # Scenario: the save fails. No marker, so a Stop is not taken for a finished save.
    def test_no_marker_when_the_save_fails(self):
        _, everything = self.save(fails=True, token='tok123')
        self.assertNotIn('MEEDYA_SAVED', everything)


if __name__ == '__main__':
    unittest.main()
