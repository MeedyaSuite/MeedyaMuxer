# Source pins: the join alerts are wired into the app (D-538, #700).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The pure rules are tested in test_join_alerts; these pins check the app calls them at the right moments."""
# sys edits the import search path.
import sys
# unittest: the standard test framework.
import unittest
# Path: object-style file paths.
from pathlib import Path

# Put tests/ on the path for the shared source reader.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The app's Swift source as one string.
from swift_source import app_source


# Protects the wiring: a failure means a join could end in the background with nobody told.
class JoinAlertsWiring(unittest.TestCase):
    # The app's Swift source, read once.
    source = app_source()

    # Scenario: the notifier exists, is installed at launch and has the Show in Finder button.
    def test_notifier_is_installed_with_the_finder_button(self):
        self.assertIn('final class JoinNotifier', self.source)
        self.assertIn('JoinNotifier.shared.install()', self.source)
        self.assertIn('JoinAlerts.showActionID', self.source)
        self.assertIn('setNotificationCategories', self.source)
        self.assertIn('JoinAlerts.finderAction(', self.source)
        self.assertIn('JoinAlerts.goneMessage(', self.source)

    # Scenario: the rules decide, the Dock bounce never waits on permission, and permission is asked lazily.
    def test_rules_decide_and_permission_is_lazy(self):
        self.assertIn('JoinAlerts.alert(kind: kind', self.source)
        self.assertIn('alreadySent: sent', self.source)
        self.assertIn('JoinAlerts.permissionStep(', self.source)
        self.assertIn('requestUserAttention(.criticalRequest)', self.source)
        # A lone join does not ask for permission when it starts.
        self.assertIn('if aloneKind != .join { prepareNotifications() }', self.source)

    # Scenario: finished, needs-attention and failed joins each tell, and a cancelled one does not.
    def test_each_ending_tells(self):
        for text in ('notifier.tell(.finished', 'notifier.tell(.needsAnswer', 'notifier.tell(.couldNotBeJoined',
                     'notifier.cancelled = stopped || stopRequested', 'JoinNotifier.shared.tell(.couldNotBeJoined'):
            self.assertIn(text, self.source)
        # The old plain "Join finished" announcement for a lone join is gone, so nobody is told twice.
        self.assertNotIn('announce(failures == 0 && reviews == 0 ? "Join finished"', self.source)

    # Scenario: each question that waits for the person says so: the one review window of a join (D-522, which replaced the separate
    # pop-ups) and the drift question of a join held for review in the Queue tab.
    def test_questions_tell(self):
        self.assertGreaterEqual(self.source.count('JoinNotifier.shared.tell(.needsAnswer'), 2)
        # The review window tells before it is shown, in the shared check.
        check = self.source[self.source.index('private func checkJoin('):]
        self.assertLess(check.index('JoinNotifier.shared.tell(.needsAnswer'), check.index('joinReview = model'))


if __name__ == '__main__':
    unittest.main()
