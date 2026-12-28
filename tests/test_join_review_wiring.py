# Source pins for the ONE review window of a join: how the app opens it, what ends it and what is sent (build 102, J9, D-522, #685).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The windows cannot be opened here, so the app side is read as source. The pure state is run by test_join_review, the glue by
test_join_review_builder and the model by test_join_review_model."""
import re
import sys
import unittest
from pathlib import Path

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from swift_source import app_source

APPLE = Path(__file__).resolve().parents[1] / 'src' / 'apple'
APP = app_source()
WINDOW = (APPLE / 'JoinReviewWindow.swift').read_text(encoding='utf-8')
BUILDER = (APPLE / 'JoinReviewBuilder.swift').read_text(encoding='utf-8')
BUILD = (APPLE.parents[1] / 'BuildApp.command').read_text(encoding='utf-8')


def function(text, signature):
    """The text of one function, from its header to the closing brace at the same indent (4 spaces)."""
    start = text.index(signature)
    return text[start:text.index('\n    }\n', start)]


class Window(unittest.TestCase):
    # Scenario: the files are in the build. A failure means the app would not build.
    def test_the_files_are_in_the_build(self):
        for name in ('JoinReviewBuilder.swift', 'JoinReviewWindow.swift'):
            self.assertIn('"$apple_src/' + name + '"', BUILD)

    # Scenario: the window is a sheet of the main window; any way of closing it that is not its own button is a Cancel; and the
    # unsure-lookup question never shows on top of it. A failure means a stray close could leave a join waiting for ever.
    def test_the_sheet_and_its_close(self):
        self.assertIn('@Published fileprivate var joinReview: JoinReviewModel?', APP)
        self.assertIn('.sheet(item: Binding<JoinReviewModel?>(get: { workflow.joinReview }, set: { if $0 == nil { workflow.joinReview?.cancel() } })) { model in', APP)
        self.assertIn('trimmingRemux == nil && trimming == nil && joinReview == nil', APP)
        self.assertIn('.interactiveDismissDisabled(true)', WINDOW)

    # Scenario: Escape cancels; Return presses Join only when the state says so; no key press API newer than macOS 13 is used.
    def test_keys(self):
        self.assertIn('Button(model.state.isChecking ? "Stop" : "Cancel") { model.cancel() }\n                    .keyboardShortcut(.cancelAction)', WINDOW)
        self.assertIn('if model.state.returnApproves {\n            button.keyboardShortcut(.defaultAction)\n        } else {\n            button\n        }', WINDOW)
        self.assertNotIn('onKeyPress', WINDOW)
        self.assertEqual(WINDOW.count('.defaultAction'), 1)

    # Scenario: Join is off until the state allows it, and the model decides once. A failure means a join could start or be queued twice.
    def test_one_decision_and_join_needs_the_state(self):
        self.assertIn('.disabled(!model.state.joinEnabled)', WINDOW)
        self.assertIn('guard decided == nil, state.joinEnabled else { return }', WINDOW)
        settle = function(WINDOW, 'private func settle(')
        self.assertIn('guard decided == nil else { return }', settle)
        for entry in ('func choose(', 'func setTick(', 'func join(', 'func useMKV(', 'func cancel('):
            self.assertIn('guard decided == nil', function(WINDOW, entry))
        # Only the latest check's result is taken (the state drops a stale one).
        self.assertIn('state.receive(check, sequence: sequence, sent: sent)', WINDOW)

    # Scenario: every control and the window itself have VoiceOver labels, and VoiceOver is told when a check ends.
    def test_voiceover(self):
        self.assertGreaterEqual(WINDOW.count('.accessibilityLabel('), 3)
        self.assertGreaterEqual(WINDOW.count('.accessibilityHint('), 4)
        self.assertIn('.announcementRequested', WINDOW)
        self.assertIn('.accessibilityAddTraits(.isHeader)', WINDOW)

    # Scenario: the words are plain: none of the inside names show in what a person reads.
    def test_plain_words(self):
        shown = ' '.join(re.findall(r'(?:Text|Button|Toggle)\("([^"]*)"', WINDOW))
        for jargon in ('worker', 'JSON', 'sequence', 'driver', 'state', 'nil', 'id:'):
            self.assertNotIn(jargon, shown)


class Driver(unittest.TestCase):
    # Scenario: Join Clips and Add to Queue ask in the one window, once, and what is sent is the frozen answers from the window's state.
    # A failure means an answer could skip the window or the job could be sent with different answers than the person agreed.
    def test_the_check_opens_one_window_and_sends_the_frozen_answers(self):
        driver = function(APP, 'private func checkJoin(')
        self.assertEqual(driver.count('JoinReviewModel('), 1)
        self.assertEqual(driver.count('joinReview = model'), 1)
        self.assertIn('confirmTitle: besideQueue ? "Add to Queue" : "Join"', driver)
        self.assertIn('guard let answers = driver.finish(state: state) else { return stopJoin("The join could not be started.") }', driver)
        self.assertIn('finishJoin(request, answers: answers,', driver)
        # Only the Join decision goes on; the others end the check.
        self.assertIn('case .join: state = model.state', driver)

    # Scenario: Stop works during a check made for the window: the model ends the worker, and a Stop pressed elsewhere cancels the review.
    def test_stop_during_a_recheck(self):
        driver = function(APP, 'private func checkJoin(')
        self.assertIn('endWorker: { stopper?.request() }', driver)
        self.assertIn('stopWasPressed: { [weak self] in self?.stopRequested ?? true }', driver)
        self.assertIn('if stopWasPressed() { settle(.cancel); break }', WINDOW)
        self.assertIn('endWorker()', function(WINDOW, 'func cancel('))

    # Scenario: the refusal box is still the way out for a refusal, and Use MKV still checks the same clips again.
    def test_refusals_use_the_box(self):
        driver = function(APP, 'private func checkJoin(')
        self.assertIn('case .refused(let refusal): return stopJoin(refusal, clips: request.clips)', driver)
        self.assertIn('case .useMKV: return stopJoin(Self.joinSwitchingWords, thenUseMKV: true)', driver)
        self.assertIn('case .refused(let refusal):\n                // The drive is too full', driver)

    # Scenario: a join with nothing to ask starts without the window, and the window's text says what is asked, not how.
    def test_no_window_when_nothing_is_asked(self):
        self.assertIn('if state.needsWindow {', function(APP, 'private func checkJoin('))

    # Scenario: Check Clips still asks nothing: it runs the one comparison and never opens the window.
    def test_check_clips_opens_no_window(self):
        driver = function(APP, 'private func checkJoin(')
        checking = driver[driver.index('if checkOnly {'):driver.index('The review (D-522, #685)')]
        self.assertNotIn('JoinReviewModel', checking)
        self.assertNotIn('driver.', checking)

    # Scenario: the worker is asked again only when the pairing or the speaker answer changes what it would find.
    def test_the_worker_is_asked_again_only_when_needed(self):
        self.assertIn('if key != lastKey {', BUILDER)
        self.assertIn('static func workerKey(', BUILDER)


class CardsAndFooter(unittest.TestCase):
    """The cards, the folded Looks right line and the fixed footer (D-562, D-563). Only a person can see the layout."""

    def test_cards_and_fold(self):
        self.assertIn('Text("Please check (\\(groups.pleaseCheck.count))")', WINDOW)
        self.assertIn('Text("Looks right (\\(groups.looksRight.count))")', WINDOW)
        self.assertIn('model.showsLooksRight.toggle()', WINDOW)
        self.assertIn('JoinReviewLayout.spoken(', WINDOW)
        self.assertIn('.truncationMode(.middle)', WINDOW)
        self.assertIn('ViewThatFits(in: .horizontal)', WINDOW)

    def test_ticks_are_in_the_footer_only(self):
        self.assertIn('JoinReviewLayout.tickWords(tick, count: count(tick))', WINDOW)
        self.assertEqual(WINDOW.count('Toggle('), 1)
        self.assertIn('scroller.scrollTo(tick.section.rawValue', WINDOW)



class DetailsNotKeptLine(unittest.TestCase):
    """b110 A6: "N details were not kept" with Show on the finished join, the finished row and the waiting row."""

    def test_the_line_is_on_all_three_places(self):
        app = (APPLE / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        pane = (APPLE / 'QueuePane.swift').read_text(encoding='utf-8')
        self.assertIn('AgreedDetailsLine(items: workflow.joinedAgreed', app)
        self.assertIn('AgreedDetailsLine(items: finished.agreedItems', pane)
        self.assertIn('AgreedDetailsLine(items: LossNotice.agreedItems(inArguments: job.arguments)', pane)
        # The finished row is given the list from the job's own arguments, which are what a saved queue keeps.
        self.assertIn('agreedItems: LossNotice.agreedItems(inArguments: job.arguments)', app)


if __name__ == '__main__':
    unittest.main()
