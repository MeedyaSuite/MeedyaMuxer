# The waiting queue survives a quit or a crash (D-315, D-378, D-387, D-355; issue #503, #542, #560, #506).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A compiled check of the saved-queue rules in src/apple/QueueStore.swift, run in a scratch folder (the real Application Support
folder is never touched), and source rules for how the app uses them. The app is not launched, no window is opened and no
real quit or crash is tried: a quit is simulated by writing the file with one store and reading it with another."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class SavedQueueProgram(unittest.TestCase):
    # Scenario: build the pure rules with the fixed cases and run them in a scratch folder.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'queue-store-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'QueueJobs.swift'),
                 str(ROOT / 'src' / 'apple' / 'QueueStore.swift'), str(ROOT / 'src' / 'apple' / 'LayoutFix.swift'),
                 str(ROOT / 'src' / 'apple' / 'DroppedFiles.swift'), str(ROOT / 'src' / 'apple' / 'EngineLines.swift'),
                 str(ROOT / 'tests' / 'queue_store_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            scratch = folder / 'scratch'
            scratch.mkdir()
            done = subprocess.run([str(program), str(scratch)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class AppUsesTheSavedQueue(unittest.TestCase):
    # Scenario: the file is in the build, read at launch, written on every change and at quit, and never starts a job.
    def test_built_in_read_at_launch_and_written_at_quit(self):
        self.assertIn('"$apple_src/QueueStore.swift"', BUILD)
        self.assertIn('Workflow.shared.restoreSavedQueue()', APP)
        self.assertIn('Workflow.shared.saveQueueNow()', APP[APP.index('func applicationWillTerminate'):])
        self.assertEqual(APP.count('didSet { scheduleClaimSync(); scheduleQueueSave() }'), 2)

    def test_restoring_never_starts_a_run(self):
        restore = function('func restoreSavedQueue()')
        for forbidden in ('startRun(', 'runQueue(', 'remuxNow('):
            self.assertNotIn(forbidden, restore)
        # An unusable file that could not be renamed is never written over.
        self.assertIn('savedQueueBlocked = true', restore)
        self.assertIn('failedJobShelf.keep(job, forRow: row.id)', restore)

    def test_a_queued_run_gives_an_older_job_the_plain_mix(self):
        self.assertIn('frozen: OlderQueue.settings(job.frozenSettings, live: Self.settingsEnvironment())', APP)

    def test_only_the_first_copy_uses_the_file(self):
        self.assertIn('ThisCopy.number == 1', APP)

    def test_a_restored_job_is_checked_again_and_not_edited(self):
        run = function('private func startRun(')
        self.assertIn('QueueRestore.recheck(record, facts: .live)', run)
        self.assertLess(run.index('QueueRestore.recheck('), run.index('success = await run('))
        self.assertIn('if recheckFailure == nil { failedJobShelf.keep(job, forRow: failedRow.id) }', run)
        self.assertIn('job.restored', function('func editPendingJob('))


class FailedRowAndPutBack(unittest.TestCase):
    # Scenario: #560 items 6 to 10. The reason comes only from the final failure line, a killed job shows no stale reason,
    # a failed job's output name is let go at once, and a put-back during a run joins that run.
    def test_only_the_final_failure_line_is_kept(self):
        self.assertIn('if FailureReason.isFinalFailureLine(line) { lastFailedLine = line }', APP)
        self.assertNotIn('if line.contains(" failed: ") { lastFailedLine = line }', APP)
        self.assertIn('worker.terminationReason == .uncaughtSignal', APP)

    def test_a_failed_job_lets_go_of_its_output_name(self):
        run = function('private func startRun(')
        failed = run[run.index('// Count the failure.'):]
        self.assertIn('reservedDestinations.remove(job.destinationKey)', failed[:failed.index('A backup that macOS started again')])
        self.assertIn('!pendingJobs.contains(where: { $0.destinationKey == job.destinationKey })', failed)

    def test_a_put_back_during_a_run_runs_in_that_run(self):
        # The loop takes the next waiting job live, so a job appended while it runs is taken in the same run (D-355, D-387).
        self.assertIn('while !next.isEmpty || (includesWaiting && !pendingJobs.isEmpty)', function('private func startRun('))
        self.assertIn('pendingJobs.append(job)', function('func putBackInQueue('))
        self.assertIn('canChangeWaitingJobs', function('func putBackInQueue('))


class FailedJobsStayInSight(unittest.TestCase):
    # Scenario (D-632): putting one failed job back pushed the other failed row out of sight, and a refusal went to a status
    # line the Queue tab does not show.
    def test_a_put_back_row_leaves_and_a_refusal_is_said(self):
        put = function('func putBackInQueue(')
        self.assertIn('FinishedRows.without(row, in: finishedJobs)', put)
        self.assertLess(put.index('pendingJobs.append(job)'), put.index('FinishedRows.without('))
        self.assertEqual(put.count('tellAboutQueueAdd('), 3)
        self.assertEqual(put.count('beside: true'), 3)
        self.assertIn('FinishedRows.without(row, in: finishedJobs)', function('func putBackAsMKV('))

    def test_clear_finished_keeps_the_failed_jobs(self):
        self.assertIn('func clearFinished() { finishedJobs = FinishedRows.failed(finishedJobs) }\n', APP)
        self.assertIn('failedJobShelf.releaseAll()', function('func clearFailed('))

    def test_the_failed_jobs_are_listed_above_the_waiting_jobs(self):
        pane = APP[APP.index('private var queuePane'):]
        self.assertLess(pane.index('failedJobsList }'), pane.index('pendingQueue(expanded: true, inList: true)'))


class TimeMachineOffTheMainThread(unittest.TestCase):
    # Scenario: #542 item 1. The tmutil and diskutil calls are made in a detached task, never in the window's own thread.
    def test_the_lookup_is_detached_and_callers_do_not_wait(self):
        lookup = function('private func timeMachineAssessments(for folders')
        self.assertIn('Task.detached', lookup)
        self.assertNotIn('timeMachineAssessmentNow', APP)
        self.assertNotIn('TimeMachineCheck.assess(outputPath: folder.path, runner: .live(), volumes: .live)', APP)
        self.assertIn('async -> [QueuedRemux]', APP)
        run = function('func runQueue(keepingLog')
        self.assertIn('await askTimeMachineForWaitingJobs()', run)
        self.assertIn('queueStarting', run)


class AuroSettingIsFrozen(unittest.TestCase):
    # Scenario: #506 item 2. Every kind of job holds the setting as it was when the job was added.
    def test_every_job_holds_the_setting(self):
        self.assertIn('var protectsUncheckedFrozen = AudioSettings.protectsUnchecked', APP)
        self.assertIn('protectUnchecked: job.protects', APP)


class SavedQueueHardening(unittest.TestCase):
    # Scenario: D-400 (#566, #506). Source rules for how the app uses the new parts; the pure rules are in the compiled check.
    def test_file_facts_are_taken_once_when_the_job_is_added(self):
        # The save uses the facts taken at add time; the disk is read at save time only when they are missing.
        save = function('func saveQueueNow()')
        self.assertIn('job.saved(added: addedFacts[job.id], facts: facts)', save)
        self.assertIn('addedFacts[job.id] == nil && !job.restored', function('private func noteAddedFacts()'))
        # It runs on every change, before the save is thought about, so a job's facts are never taken late.
        schedule = function('private func scheduleQueueSave()')
        self.assertLess(schedule.index('noteAddedFacts()'), schedule.index('guard savedQueueRead'))

    def test_review_and_put_back_rows_are_saved_and_come_back(self):
        save = function('func saveQueueNow()')
        self.assertIn('review: review, putBack: putBack', save)
        restore = function('func restoreSavedQueue()')
        self.assertIn('queue.review ?? []', restore)
        self.assertIn('queue.putBack ?? []', restore)
        # A changed list is saved soon, like the waiting list.
        for name in ('stoppedReviews: [StoppedReview] = [] { didSet { scheduleQueueSave() } }',
                     'finishedJobs: [FinishedJob] = [] { didSet { scheduleQueueSave() } }',
                     'FailedJobShelf<QueuedRemux>() { didSet { scheduleQueueSave() } }'):
            self.assertIn(name, APP)

    def test_restored_jobs_are_checked_against_jobs_added_during_launch(self):
        self.assertIn('existing: queuedFiles, reserved: reservedDestinations', function('func restoreSavedQueue()'))

    def test_an_in_place_update_never_writes_over_the_new_copy(self):
        move = APP[APP.index('private static func openAndQuit('):]
        move = move[:move.index('/// Shows an alert and returns the index')]
        self.assertLess(move.index('Workflow.shared.handOverQueue()'), move.index('ThisCopy.slots.release()'))
        self.assertIn('Workflow.shared.resumeQueue()', move)
        self.assertIn('!queueHandedOver', function('func saveQueueNow()'))
        self.assertIn('!queueHandedOver', function('private func scheduleQueueSave()'))

    def test_review_jobs_hold_no_output_name_after_a_restart(self):
        # A job stopped for review holds no name in a session, so restoring one must not reserve a name either.
        review = function('func restoreSavedQueue()')
        review = review[review.index('queue.review ?? []'):review.index('queue.putBack ?? []')]
        self.assertNotIn('reservedDestinations.insert', review)

    def test_no_question_after_the_queue_was_handed_over(self):
        self.assertEqual(APP.count('!Workflow.shared.queueHandedOver'), 2)
        self.assertIn('if !queueSaveFailed { queueHandedOver = true }', APP)

    def test_a_put_back_refreshes_the_file_facts_of_a_restored_job(self):
        self.assertIn('job.savedRecord?.inputs = record.inputs.map { FileFacts.live.saved($0.path) }', function('func putBackInQueue('))

    def test_the_file_is_version_2_when_it_has_a_new_field(self):
        store = (ROOT / 'src' / 'apple' / 'QueueStore.swift').read_text(encoding='utf-8')
        self.assertIn('static let currentVersion = 3', store)
        self.assertIn('version: holdsSettings ? 3 : usesNew ? 2 : 1', store)

    def test_the_quit_question_does_not_over_promise(self):
        self.assertEqual(APP.count('QueueJobRules.waitingWords(waiting, kept: Workflow.shared.queueIsKept)'), 2)
        self.assertNotIn('QueueJobRules.waitingWords(waiting)', APP)

    def test_the_chapter_save_also_asks_about_jobs_stopped_for_review(self):
        start = APP.index('target.queueClash = { [weak self] file in')
        self.assertIn('self.stoppedReviews.map(\\.job.files)', APP[start:start + 700])

    def test_sound_settings_are_frozen_with_the_job(self):
        self.assertIn('var frozenAudio: FrozenAudio? = AudioSettings.frozenNow', APP)
        self.assertIn('audio: job.frozenAudio', APP)
        self.assertIn('if let audio { environment.merge(audio.environment)', APP)
        self.assertIn('frozenAudio: FrozenAudio(record)', APP)


if __name__ == '__main__':
    unittest.main()
