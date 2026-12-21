# Tests for D-498: a queued join that hits the sound drift question is held for review instead of stopping the queue, and the "cannot be forecast"
# notice says the right thing for each choice (issue #671). The window cannot be opened here, so the app side is read as source.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""D-498 wiring (source contract) and the unforecast notice per over-the-limit choice."""
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import remux_helper as worker

APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
STORE = (ROOT / 'src' / 'apple' / 'QueueStore.swift').read_text(encoding='utf-8')


def region(start, end):
    """The app's text from `start` up to `end`."""
    first = APP.index(start)
    return APP[first:APP.index(end, first)]


class QueuedJoinIsHeld(unittest.TestCase):
    def test_the_queue_run_holds_the_join_before_asking(self):
        run = region('var heldDrift: [JoinSoundDrift.Item] = []', 'A backup that macOS started again')
        # The hold comes before the box, so a queued join never reaches approveSoundDrift.
        hold = run.index('JoinSoundDrift.holdsForReview(queued: includesWaiting')
        self.assertLess(hold, run.index('approveSoundDrift(driftItems)'))
        self.assertIn('stoppedReviews.append(StoppedReview(job: job, items: [], drift: heldDrift))', run)
        self.assertIn('outcome = .stoppedForReview', run[run.index('!heldDrift.isEmpty'):])

    def test_the_review_answers_with_the_box_and_agrees_only_on_join_anyway(self):
        review = region('private func reviewDrift(', 'Remove a stopped job from the list')
        self.assertIn('approveSoundDrift(review.drift)', review)
        self.assertIn('argumentsAgreeing(review.job.arguments, to: review.drift)', review)
        self.assertIn('pendingJobs.insert(job, at: 0)', review)
        # Choose MKV and Cancel put nothing in the queue.
        self.assertEqual(review.count('pendingJobs.insert'), 1)

    def test_the_figures_are_kept_in_the_saved_queue(self):
        self.assertIn('var drift: String? = nil', STORE)
        self.assertIn('drift: Self.encodedDrift($0.drift)', APP)
        self.assertIn('drift: Self.decodedDrift(kept.drift)', APP)

    def test_a_watched_join_still_asks_at_once(self):
        self.assertIn('switch approveSoundDrift(driftItems)', APP)


class UnforecastNotice(unittest.TestCase):
    def notice(self, mode):
        """The notice for a join with a cut clip under each choice (no media is read: a cut clip is not forecast)."""
        limit = worker.JoinDriftPolicy(100, 20, mode) if mode != 'refuse' else 20
        sources = [Path('a.mp4'), Path('b.mp4')]
        return worker.predict_join_drift(sources, [None, None], [(None, Fraction(5)), (None, None)], None, '.mp4', limit)['line']

    def test_ask_says_asked_when_it_runs(self):
        self.assertIn('asked when the join runs', self.notice('ask'))

    def test_keep_says_made_with_the_drift_in_the_run_log(self):
        text = self.notice('keep')
        self.assertIn('Run Log', text)
        self.assertNotIn('told before anything is saved', text)

    def test_refuse_says_refused(self):
        self.assertIn('refused', self.notice('refuse'))

    def test_no_choice_promises_to_be_told_before_saving(self):
        for mode in ('ask', 'keep', 'refuse'):
            self.assertNotIn('told before anything is saved', self.notice(mode))


if __name__ == '__main__':
    unittest.main()
