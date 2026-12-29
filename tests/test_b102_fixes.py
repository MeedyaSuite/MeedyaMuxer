# Source pins for the fixes made after the Opus review of the b102 work (S2, S3, M1 to M5).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Reads the app and engine source and checks the review fixes are in place. Nothing is run or launched."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
ENGINE = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')


class DiscSavedReachesTheApp(unittest.TestCase):
    # Scenario (S2): the engine's disc line carries the run token, so a disc's own text cannot forge it.
    def test_engine_sends_the_token(self):
        self.assertIn("app_message('MEEDYA_DISC_SAVED', saved_report)", ENGINE)
        self.assertNotIn("print('MEEDYA_DISC_SAVED='", ENGINE)

    # Scenario (S2): the app accepts the line only with this run's token and uses its path and note for the row.
    def test_app_reads_it_with_the_token(self):
        self.assertIn('line.hasPrefix("MEEDYA_DISC_SAVED=\\(runToken):")', MAIN)
        self.assertIn('discSavedByWorker = nil', MAIN)
        block = MAIN[MAIN.index('let discSaved = job.jobKind == .discSave'):]
        block = block[:block.index('outcome = .done')]
        self.assertIn('discSaved?.path ?? job.folder', block)
        self.assertIn('"Saved as " + savedName', block)
        self.assertIn('discSaved?.note', block)
        self.assertIn('savedPath: layoutNote == nil ? savedPath : nil', block)  # a layout fix saves no new file (D-596)
        self.assertIn('savedPathForSummary = layoutNote == nil ? savedPath : nil', block)


class QueueAndUndoFixes(unittest.TestCase):
    # Scenario (S3): the wait for an editor can leave nothing to take; the loop ends instead of removing from an empty list.
    def test_no_remove_from_an_empty_queue(self):
        at = MAIN.index('if next.isEmpty && pendingJobs.isEmpty { break }')
        self.assertLess(at, MAIN.index('let job = next.isEmpty ? pendingJobs.removeFirst()'))
        self.assertIn('workflow.trimmingRemux != nil || workflow.chapterTarget != nil }', MAIN)

    # Scenario (M1): Undo refuses a row whose trim was typed in the other unit and keeps the step.
    def test_undo_refuses_a_trim_in_the_other_unit(self):
        body = MAIN[MAIN.index('private func restoreFiles(_ step: UndoStep) {'):]
        refusal = body.index('.leaveOut {')
        self.assertLess(refusal, body.index('_ = listUndo.pop()'))
        self.assertIn('cannot come back: its trim was typed in the other unit', body)

    # Scenario (M2): Run Now starts nothing when no file was added.
    def test_run_now_needs_an_added_file(self):
        body = MAIN[MAIN.index('func remuxAllNow() {'):]
        body = body[:body.index('runQueue(keepingLog: true)')]
        self.assertIn('guard addedNow > 0 else', body)
        self.assertNotIn('guard !pendingJobs.isEmpty else', body)

    # Scenario (M3): a remux and its IAMF copy are removed and brought back together.
    def test_the_copy_comes_back_with_its_job(self):
        self.assertIn('memory.companions.append(', MAIN)
        self.assertIn('let together = [memory] + memory.companions', MAIN)

    # Scenario (M4): a restored row with lossless sound is checked for Auro-3D.
    def test_restored_rows_are_checked_for_auro(self):
        body = MAIN[MAIN.index('private func restoreFiles(_ step: UndoStep) {'):]
        body = body[:body.index('private func restoreJob')]
        self.assertIn('if auroDetection[source] == nil && hasLosslessAudio(source) { detectAuro([source]) }', body)

    # Scenario (M5): Stop works while the queue waits for an editor, and cancels the waiting.
    def test_stop_while_waiting_for_an_editor(self):
        self.assertIn('(activeJob != nil || joining || waitingForEditor)', MAIN)
        self.assertIn('if bounced && stopRequested { stopped = true; break }', MAIN)


if __name__ == '__main__':
    unittest.main()
