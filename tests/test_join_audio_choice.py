# The join audio box: the pre-selection Setting, the "Not offered" reasons and the one list of losses (D-485 to D-491, issue #661, stage 4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for how the app shows the worker's join audio choices, and a compiled check of the pure rules in
src/apple/JoinAudioChoice.swift. The app is not launched here and no window is opened."""
import re
import shutil
import sys
import unittest
from pathlib import Path

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_completion_action as harness

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
CHECKING = (ROOT / 'src' / 'apple' / 'JoinChecking.swift').read_text(encoding='utf-8')
BUILDER = (ROOT / 'src' / 'apple' / 'JoinReviewBuilder.swift').read_text(encoding='utf-8')
WINDOW = (ROOT / 'src' / 'apple' / 'JoinReviewWindow.swift').read_text(encoding='utf-8')
PURE = (ROOT / 'src' / 'apple' / 'JoinAudioChoice.swift').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = APP.index(signature)
    return APP[start:APP.index('\n    }\n', start)]


class JoinAudioChoiceSource(unittest.TestCase):
    # Scenario: the file is compiled into the app. A failure means the box and Setting would not build.
    def test_the_file_is_in_the_app_build(self):
        self.assertIn('"$apple_src/JoinAudioChoice.swift"', BUILD)

    # Scenario: the Setting is stored under one key, read in one place for the box, and shown on the Joining page with its
    # default and a plain note. A failure means the Setting would not reach the box or would have no help text.
    def test_the_setting_is_stored_shown_and_read(self):
        self.assertEqual(re.findall(r'static let key = "([^"]+)"', PURE), ['join.audioPreselect'])
        self.assertIn('@AppStorage(JoinAudioChoice.key) private var audioPreselect = "majority"', APP)
        self.assertIn('"When joined audio must be converted, select first"', APP)
        self.assertIn('UserDefaults.standard.string(forKey: JoinAudioChoice.key)', function('private func checkJoin('))
        # The default is "match the format of the longest clip" (D-492, which replaced the running-time rule of D-487).
        self.assertIn('Match the format of the longest clip (Recommended)', PURE)
        self.assertNotIn('most of the running time', PURE)
        # The Setting never skips the question (D-487): the review window asks it whenever the audio differs (and only then).
        self.assertIn('guard !check.ready else { return [] }', BUILDER)
        self.assertIn('JoinAudioChoice.preselectedIndex(references: answers.map(\\.reference)', BUILDER)

    # Scenario: the review window shows why a choice is missing, labels each menu for VoiceOver and shows the detail of the chosen answer.
    # A failure means a missing answer would be a mystery, or the window could not be used with VoiceOver.
    def test_the_window_shows_reasons_and_is_labelled(self):
        self.assertIn('"Not offered: " + reasons.joined(separator: " ")', BUILDER)
        self.assertIn('.accessibilityLabel(question.group.isEmpty ? question.prompt : "\\(question.group), \\(question.prompt)")', WINDOW)
        self.assertIn('Text(question.options[chosen].detail)', WINDOW)
        self.assertIn('Text(question.note)', WINDOW)
        # The worker's recommended answer is named as such.
        self.assertIn('" (Recommended)"', WINDOW)
        # Return approves only when every question is on the answer the worker recommends, never one a Setting selected (D-497).
        self.assertIn('if model.state.returnApproves {\n            button.keyboardShortcut(.defaultAction)', WINDOW)
        self.assertIn('JoinAudioChoice.returnApproves(selected: all.map', (ROOT / 'src' / 'apple' / 'JoinReview.swift').read_text(encoding='utf-8'))

    # Scenario: the choice is made in the same window as the one loss list, and the list follows the choice: the join's own losses plus
    # the chosen answer's only. A failure means the person could agree to losses of an answer they did not choose, or a conversion would
    # fail with "not agreed" (night-mode values of every Dolby or DTS conversion).
    def test_the_choice_and_the_one_loss_list_follow_each_other(self):
        state = (ROOT / 'src' / 'apple' / 'JoinReview.swift').read_text(encoding='utf-8')
        self.assertIn('JoinAudioChoice.lossesToAgree(all: check.allLosses, answers: offered, chosen: chosen)', state)
        self.assertIn('JoinAudioChoice.lossesToAgree(all: everything', CHECKING)
        # What is agreed is exactly what the state shows, sent with the same four fields as before.
        self.assertIn('options["acceptedLosses"] = LossNotice.ids(agreeable)', BUILDER)
        self.assertIn('LossNotice.agreeable(approval.losses)', BUILDER)
        self.assertIn('let losses: Lenient<[LossItem]>?', CHECKING)
        # The window is made once, inside the shared check (the queue uses the same check, so a queued join carries the same ids).
        self.assertEqual(len(re.findall(r'JoinReviewModel\(', APP)), 1)

    # Scenario: the guide says what the box offers and the Setting does. A failure means a person could not find the help.
    def test_the_guide_describes_the_box_and_the_setting(self):
        for words in ('When joined audio must be converted, select first', 'Not offered', 'DTS', 'night-mode', 'FLAC'):
            self.assertIn(words, GUIDE, words)


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class JoinAudioChoiceProgram(unittest.TestCase):
    # Scenario: compile the pure rules with their fixed cases and run them.
    def test_the_fixed_cases_pass(self):
        harness.build_and_run(self, ['JoinAudioChoice.swift', 'LossNotice.swift', 'SettingsStore.swift'], 'join_audio_choice_check.swift')


if __name__ == '__main__':
    unittest.main()
