# Build 102 review fixes in the app (S-4, M-3, M-5, M-6, M-7 and the smaller items): the wiring, read as text because nothing here opens a window.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Each test names the review item it protects; a failure means the old fault is back."""
# sys puts the sibling modules on the path.
import sys
# unittest is the test framework.
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from swift_source import app_source  # noqa: E402

APP = app_source()
ROOT = Path(__file__).resolve().parents[1]


# Cuts one function's text out of the app source: from its signature to the next blank-line-separated doc comment.
def body(signature):
    # The text from the signature on.
    text = APP.split(signature, 1)[1]
    # Up to the next function's doc comment.
    return text.split('\n    /// ', 1)[0]


# Protects the join and quit wiring fixed after the build 102 review.
class AppWiring(unittest.TestCase):
    # Scenario: "Use MKV" works for a check made beside a running queue and says so in words when it cannot start (S-4).
    def test_use_mkv_beside_a_queue(self):
        use = body('func useMKVForJoin()')
        self.assertIn('!running || (queueRunning && joinRerunBesideQueue)', use)
        self.assertIn('status = "The clips cannot be checked again just now', use)

    # Scenario: a join brought back from the queue reads its clip lengths again (M-6).
    def test_edit_join_reads_the_clip_facts(self):
        self.assertIn('readClipFacts(files)', body('private func editJoinJob('))

    # Scenario: a Stop pressed during Check Clips shows no "could not be joined" box (M-7).
    def test_a_stop_shows_no_refusal_box(self):
        refusal = body('private func stopJoin(_ refusal: JoinRefusal, clips: [JoinClip])')
        self.assertLess(refusal.index('joining && stopRequested'), refusal.index('refusalBoxToShow = box'))

    # Scenario: quitting, and the after-queue actions, know about a Look Up save (M-3).
    def test_a_lookup_save_holds_quit_and_after_queue_actions(self):
        self.assertIn('if LookUpWindows.isSaving { return', APP)
        quit_text = APP.split('func applicationShouldTerminate(')[1].split('final class')[0]
        self.assertIn('alert.messageText = "Stop saving?"', quit_text)
        self.assertIn('LookUpWindows.stopAll()', quit_text)

    # Scenario: a Mac power-off with a job and a Look Up save running stops the save too, before the job's stop-and-quit.
    def test_power_off_stops_a_lookup_save_too(self):
        quit_text = APP.split('func applicationShouldTerminate(')[1].split('final class')[0]
        power = quit_text.split('if Workflow.shared.canStop && Workflow.shared.powerOffRequested {')[1].split('// A job is running and the person is quitting.')[0]
        self.assertIn('LookUpWindows.stopAll()', power)
        self.assertLess(power.index('LookUpWindows.stopAll()'), power.index('Workflow.shared.stopThenQuit()'))

    # Scenario: switching Time/Frame compares every typed box of both tabs, not only the clips that were typed at the start (M-5).
    def test_unit_switch_notices_any_box_typed_meanwhile(self):
        change = body('fileprivate func changeTrimUnit(to unit: String)')
        self.assertIn('joinSnapshot', change)
        self.assertIn('remuxSnapshot', change)
        self.assertIn('typedOnly(joinRanges) == joinSnapshot', change)


if __name__ == '__main__':
    unittest.main()
