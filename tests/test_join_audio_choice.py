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
        self.assertIn('UserDefaults.standard.string(forKey: JoinAudioChoice.key)', function('private func chooseAudioConversion('))
        # The default is "match the format of the longest clip" (D-492, which replaced the running-time rule of D-487).
        self.assertIn('Match the format of the longest clip (Recommended)', PURE)
        self.assertNotIn('most of the running time', PURE)
        # The Setting never skips the box (D-487): the box is asked whenever the audio differs.
        self.assertIn('if !check.ready {', function('private func checkJoin('))

    # Scenario: the box shows why a choice is missing, labels the radios for VoiceOver and gives tooltips. A failure means a
    # missing answer would be a mystery, or the box could not be used with VoiceOver.
    def test_the_box_shows_reasons_and_is_labelled(self):
        box = APP[APP.index('private final class ConversionPrompt'):APP.index('/// One picture shape of a recording')]
        self.assertIn('"Not offered:"', box)
        self.assertIn('setAccessibilityLabel(choice.title', box)
        self.assertIn('setAccessibilityHelp(', box)
        self.assertIn('radio.toolTip = choice.detail', box)
        self.assertIn('JoinAudioChoice.preselectedIndex(', box)
        # Return approves only the answer the worker recommends, never one a Setting selected.
        self.assertIn('action.keyEquivalent = selected.recommended ? "\\r" : ""', box)

    # Scenario: the choice is made BEFORE the one loss list is shown, and the list holds the join's own losses plus the chosen
    # answer's only. A failure means the person could agree to losses of an answer they did not choose, or a conversion would
    # fail with "not agreed" (night-mode values of every Dolby or DTS conversion).
    def test_the_box_comes_before_the_one_loss_list_and_the_list_follows_the_choice(self):
        shared = function('private func checkJoin(')
        self.assertLess(shared.index('chooseAudioConversion('), shared.index('approveJoinLosses('))
        # The list is worked out by the check's own rules (JoinChecking.swift), from the answer the box gave.
        self.assertIn('review.lossesToAgree(chosenAnswer: chosenAnswer, chosenAnswers: chosenAnswers)', shared)
        self.assertIn('JoinAudioChoice.lossesToAgree(all: everything', CHECKING)
        self.assertIn('answers.options["acceptedLosses"] = LossNotice.ids(LossNotice.agreeable(losses))', shared)
        self.assertIn('let losses: Lenient<[LossItem]>?', CHECKING)
        # The box is reached once, inside the shared check (the queue uses the same check, so a queued join carries the same ids).
        self.assertEqual(len(re.findall(r'chooseAudioConversion\(', APP)), 2)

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
