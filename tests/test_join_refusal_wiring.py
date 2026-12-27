# Source pins for the refusal box, Check Clips and "Use MKV" wiring in the Joining tab (D-539, D-535, D-523; issues #701, #698, #686).
# The windows cannot be opened here, so the app side is read as source; the words and rules are tested by test_join_refusal.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Wiring of the join refusal box, Check Clips and the put-back as MKV (source contract)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import swift_source

APP = (swift_source.APPLE / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


def region(start, end):
    """The app's text from `start` up to `end`."""
    first = APP.index(start)
    return APP[first:APP.index(end, first)]


class RefusalBoxWiring(unittest.TestCase):
    # A refused check shows the box built by the rules, not a plain alert.
    def test_a_refusal_builds_the_box_from_the_rules(self):
        body = region('private func stopJoin(_ refusal: JoinRefusal', 'private func showRefusalBox')
        # D-570: the box is built by JoinRefusal.box(format:), which hands every blocker to the rules.
        self.assertIn('refusal.box(format: joinFormat)', body)
        rules = (swift_source.APPLE / 'JoinChecking.swift').read_text(encoding='utf-8')
        self.assertIn('JoinRefusalRules.box(reason: reason, kind: kind.rawValue', rules)
        self.assertIn('offersMKV(workerSaysMKV: useMKV, format: format), items: items)', rules)
        self.assertIn('refusalBoxToShow = box', body)

    # With a box, the older alert beside a running queue is not shown as well.
    def test_the_old_alert_is_replaced_for_refusals(self):
        body = region('private func stopJoin(_ message: String) {', 'private static let joinCancelledWords')
        self.assertIn('box == nil', body)
        self.assertIn('refusalBoxToShow = nil', body)
        self.assertIn('showRefusalBox(box)', body)

    # VoiceOver is told the spoken text.
    def test_voiceover_reads_the_box(self):
        self.assertIn('.announcement: box.spoken', APP)
        self.assertIn('.accessibilityLabel(box.spoken)', APP)

    # All four buttons act, and Return / Escape are the default / cancel buttons.
    def test_every_button_is_wired(self):
        view = region('private struct JoinRefusalBoxView', 'Which Start or End box')
        for call in ('useMKVForJoin()', 'showJoinRefusalDetails()', 'chooseFolderAfterRefusal()', 'dismissJoinRefusal()'):
            self.assertIn(call, view)
        self.assertIn('.keyboardShortcut(.defaultAction)', view)
        self.assertIn('.keyboardShortcut(.cancelAction)', view)

    # Use MKV: same entry point re-run, nothing queued twice, nothing while busy.
    def test_use_mkv_reruns_the_same_check(self):
        check = region('private func checkJoin(', 'let beside = besideQueue')
        self.assertIn('joinRerun = { [weak self] in self?.checkJoin(besideQueue: besideQueue, checkOnly: checkOnly, then: proceed) }', APP)
        body = region('func useMKVForJoin()', 'func showJoinRefusalDetails')
        self.assertIn('guard let again = joinRerun else { return }', body)
        self.assertIn('guard !joinTabLocked, !running || (queueRunning && joinRerunBesideQueue) else', body)
        self.assertIn('joinFormat = "mkv"', body)
        self.assertLess(body.index('joinFormat = "mkv"'), body.index('again()'))
        self.assertIn('checkOnly', check)

    # A changed list or format forgets an old refusal.
    def test_an_old_box_is_forgotten(self):
        self.assertGreaterEqual(APP.count('joinRefusalBox = nil'), 4)

    # The watched drift box's Choose MKV switches and re-checks.
    def test_watched_drift_choose_mkv_switches(self):
        # The review window's "Use MKV" ends the check the same way the old drift box's Choose MKV did.
        body = region('case .useMKV: return', 'case .refused(let refusal)')
        self.assertIn('thenUseMKV: true', body)
        self.assertIn('useMKVForJoin()', region('private func stopJoin(_ message: String, thenUseMKV', 'Ends a join before'))


class CheckClipsWiring(unittest.TestCase):
    # Check Clips is a button that runs checkJoin in check-only mode, with no questions and no queueing.
    def test_the_button_runs_the_check_only(self):
        self.assertIn('Button("Check Clips", action: workflow.checkClips)', APP)
        self.assertIn('checkJoin(checkOnly: true) { _, _ in }', APP)

    # The check-only branch comes before every question and the job is never made.
    def test_check_only_asks_nothing_and_writes_nothing(self):
        body = region('if checkOnly {\n                var answers', 'The review (D-522, #685)')
        self.assertIn('stopJoin(JoinCheckSummary.line(', body)
        self.assertNotIn('proceed(', body)
        self.assertNotIn('JoinReviewModel', body)
        self.assertNotIn('finishJoin', body)

    # It is not run automatically.
    def test_not_automatic(self):
        self.assertNotIn('checkClips() }', region('var joinList', 'fileprivate var joinSources'))


class PutBackAsMKV(unittest.TestCase):
    # A drift-held join put back via Choose MKV returns in the tab as MKV and is checked again, without altering the frozen job.
    def test_choose_mkv_puts_the_join_back_as_mkv(self):
        body = region('private func reviewDrift(', 'Remove a stopped job from the list')
        self.assertIn('editJoinJob(review.job, format: "mkv")', body)
        self.assertIn('stoppedReviews.removeAll { $0.id == review.id }', body)
        self.assertEqual(body.count('pendingJobs.insert'), 1)

    def test_edit_in_another_format_requeues_through_the_normal_check(self):
        body = region('private func editJoinJob(', 'Look at a job that stopped')
        self.assertIn('joinFormat = format ?? setup.format', body)
        self.assertIn('if format != nil { addJoinToQueue() }', body)

    # Putting a failed job back from the shelf does not change its frozen fields.
    def test_the_failed_shelf_put_back_keeps_the_job_as_it_was(self):
        body = region('func putBackInQueue(row: UUID)', 'Whether a failed Queue row offers')
        self.assertNotIn('joinFormat', body)
        self.assertNotIn('.arguments =', body)


class FailureWordsWiring(unittest.TestCase):
    # b110 A1: a join that fails says why in the status line; "See the Run Log" alone is only the answer when there is no reason.
    def test_no_failed_join_ends_in_only_see_the_run_log(self):
        self.assertNotIn('failures > 0 ? "Joining failed. See the Run Log."', APP)
        self.assertNotIn('failures > 0 ? "Remux failed. See the Run Log."', APP)
        self.assertIn('FailureReason.statusLine(what: "Joining"', APP)
        self.assertIn('FailureReason.statusLine(what: "Remux"', APP)

    # A refusal line sent by a running job (with the run token) opens the same box a refused check opens.
    def test_a_job_refusal_opens_the_box(self):
        self.assertIn('JoinRefusalLine.parse(line, token: runToken)', APP)
        body = region('if failures > 0, !stopped, let refusal = failedJoinRefusal', 'Stopped: reset the progress bar')
        self.assertIn('showRefusalBox(refusal.box(format: joinFormat))', body)

    # The failed row's reason comes from the refusal line first, and the notification says the same.
    def test_the_row_and_the_notification_use_one_sentence(self):
        self.assertIn('lastJoinRefusal.map { FailureReason.sentence(fromLine: "The join failed: " + $0.reason) }', APP)
        self.assertIn('reason: lastFailureSentence ?? FailureReason.sentence(fromLine: lastFailedLine))', APP)

    # Put Back as MKV reuses the drift answer's way back to the Joining tab, and only a join with a kept set-up offers it.
    def test_put_back_as_mkv(self):
        body = region('func canPutBackAsMKV(row: UUID)', 'Parse the worker')
        self.assertIn('editJoinJob(job, format: "mkv")', body)
        self.assertIn('FailureReason.suggestsMKV(finished.note)', body)
        self.assertIn('Put Back as MKV', swift_source.app_source())

    # While a queue runs, Metadata does not point to a Run Log the read never wrote to.
    def test_metadata_read_during_a_queue_names_its_reason(self):
        self.assertIn('FailureReason.metadataReadWords(lines: result.lines)', APP)
        self.assertNotIn('The tags could not be read. See the Run Log.', APP)


if __name__ == '__main__':
    unittest.main()
