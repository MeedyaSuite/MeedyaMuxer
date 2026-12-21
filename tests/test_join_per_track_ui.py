# The per-track "Convert this track to..." menu of the join box and the speaker question's matrix wording (D-487, D-488, D-492, D-494, issue #661, stages 7b and 5b).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source-contract tests for the app side of the per-track menu. The window cannot be opened here, so these read the source for the
rules a person would meet: one labelled menu for each track, the worker's own answers, Return only for the recommended set, the job
field and the exact losses agreed. The pure rules are compiled and run by test_join_audio_choice.py (join_audio_choice_check.swift)."""
import sys
import unittest
from pathlib import Path

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
PURE = (ROOT / 'src' / 'apple' / 'JoinAudioChoice.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


def region(start, end):
    """The app's text from `start` up to `end`."""
    first = APP.index(start)
    return APP[first:APP.index(end, first)]


class PerTrackBox(unittest.TestCase):
    # Scenario: the check result is decoded with the per-track list, optional so an older worker still works. A failure means a
    # newer worker's menus would be ignored, or an older worker would fail to decode.
    def test_the_check_decodes_tracks_and_matrix_lines(self):
        check = region('private struct JoinCheck: Decodable', 'private final class ConversionPrompt')
        self.assertIn('let tracks: Lenient<[TrackChoice]>?', check)
        self.assertIn('let matrixStereo: [String]?', check)
        self.assertIn('let notOffered: [String]?', check)
        self.assertIn('let output: Int', check)

    # Scenario: the box has one menu for each track, labelled for VoiceOver with the track's name, with a tooltip and the detail of
    # the selected answer, and it scrolls when tall. A failure means a person using VoiceOver could not tell the menus apart.
    def test_one_labelled_menu_for_each_track(self):
        box = region('private final class TrackConversionPrompt', '/// One picture shape of a recording')
        for text in ('NSPopUpButton', '"Convert this track to:"', 'JoinAudioChoice.menuLabel(for: track.label)', 'setAccessibilityHelp(',
                     'toolTip = option.detail', 'NSScrollView', '* 0.6', '"The sound differs on \\(tracks.count) tracks. Choose what each one becomes."',
                     'JoinAudioChoice.preselectedIndex(', '  (Recommended)'):
            self.assertIn(text, box)
        # The reasons other answers are not offered, for each track.
        self.assertIn('"Not offered: "', box)
        self.assertIn('Answers not offered for', box)

    # Scenario: Return approves only when every menu is on the answer the worker recommends. A failure means a stray Return key could
    # accept a Setting's choice or a changed menu.
    def test_return_only_for_the_recommended_set(self):
        box = region('private final class TrackConversionPrompt', '/// One picture shape of a recording')
        self.assertIn('JoinAudioChoice.returnApproves(selected: menus.map(\\.indexOfSelectedItem), recommended: recommended)', box)
        self.assertIn('action.keyEquivalent = ', box)
        self.assertIn('keyEquivalent = "\\u{1b}"', box)

    # Scenario: two or more differing tracks use the menus; one differing track and an older worker keep the whole-join box. A failure
    # means one of the two paths would be lost.
    def test_the_two_paths(self):
        join = region('private func checkJoin(', 'private func stopJoinForSpace')
        self.assertIn('JoinAudioChoice.usesPerTrack(trackCount:', join)
        self.assertIn('chooseTrackConversions(menus)', join)
        self.assertIn('chooseAudioConversion(check.options, differences: check.differences)', join)
        self.assertIn('options["convertAudioTracks"] = answers', join)
        self.assertIn('options["convertAudioTo"] = reference', join)
        # A track with no answer cannot be joined: the join stops with the reasons rather than asking.
        self.assertIn('menus.contains { $0.options.isEmpty }', join)

    # Scenario: what is shown is what is agreed, with several chosen answers (D-113). A failure means the person could agree to a
    # loss of an answer they did not choose, or a conversion would be refused as not agreed.
    def test_the_losses_agreed_are_the_chosen_answers_only(self):
        join = region('private func checkJoin(', 'private func stopJoinForSpace')
        self.assertIn('chosen: chosenAnswers', join)
        self.assertIn('menus.flatMap { $0.options.map { $0.losses?.value ?? [] } }', join)
        self.assertIn('LossNotice.ids(LossNotice.agreeable(losses))', join)
        self.assertIn('static func lossesToAgree(all: [LossItem], answers: [[LossItem]], chosen: Set<Int>)', PURE)

    # Scenario: a queued join keeps the job text it was checked with, so the per-track field travels with it. A failure means a queued
    # join could lose its per-track answers.
    def test_a_queued_join_carries_the_field(self):
        join = region('private func checkJoin(', 'private func stopJoinForSpace')
        self.assertIn('arguments: ["--join", json]', join)
        self.assertIn('jsonString(options)', join)


class SpeakerQuestion(unittest.TestCase):
    # Scenario: the speaker question names the matrix stereo tracks and says what upmixing does and cannot do (D-488). A failure means
    # the wording of the decision would not reach the person.
    def test_the_matrix_wording(self):
        ask = region('private func chooseSpeakers(', 'private func approveJoinLosses')
        self.assertIn('matrix: [String] = []', ask)
        self.assertIn('JoinAudioChoice.matrixNote(matrix)', ask)
        self.assertIn('chooseSpeakers(matrix: check.matrixStereo ?? [])', APP)
        self.assertIn('Approximate surround upmix (not Dolby Pro Logic)', PURE)
        self.assertIn('it is not a Dolby Pro Logic decoder', PURE)
        # Keep Speakers stays the first, default button (D-016).
        self.assertLess(ask.index('"Keep Speakers"'), ask.index('"Upmix or Downmix"'))

    # Scenario: the lossless answers are named in the order ALAC, FLAC, PCM in the Setting's help. A failure means the help would
    # name only some of them.
    def test_the_setting_help_names_the_lossless_choices(self):
        self.assertIn('Lossless ALAC', PURE)
        self.assertIn('static let alacReference = -3', PURE)

    # Scenario: the guide describes the per-track menu and the lossless order, and uses no four-hash headings. A failure means the
    # help would be untrue.
    def test_the_guide(self):
        self.assertIn('One menu for each differing track', GUIDE)
        self.assertIn('ALAC, then FLAC, then PCM', GUIDE)
        self.assertNotIn('\n####', GUIDE)


if __name__ == '__main__':
    unittest.main()
