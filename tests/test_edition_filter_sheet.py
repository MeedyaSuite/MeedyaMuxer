# Source-level checks of the "Generate Edition from Chapter Filter" sheet (#392 WP-4; D-136, D-237, D-239, D-240).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The sheet is Swift and the app was not launched, so no window was opened or clicked. What is checked here is the text
of src/EditionFilterSheet.swift and the hooks in src/ChapterEditor.swift: the safe defaults (play by default off, worked-out
ends off), the five-second guard, the shared rule for typed values, the menu entries, the extra column and the labels for
VoiceOver. The job and reply shapes are checked against the real worker in tests/test_chapter_editor_contract.py, and the
Undo step in tests/test_chapter_editor_session.py."""
from pathlib import Path
import re
import unittest

SRC = Path(__file__).resolve().parents[1] / 'src'
SHEET = (SRC / 'EditionFilterSheet.swift').read_text(encoding='utf-8')
EDITOR = (SRC / 'ChapterEditor.swift').read_text(encoding='utf-8')
MODEL = (SRC / 'ChapterModel.swift').read_text(encoding='utf-8')


class SafeDefaults(unittest.TestCase):
    def test_nothing_risky_is_on_until_the_person_turns_it_on(self):
        # D-240: the new set is not the default set; D-239: ends are not guessed without consent.
        self.assertIn('@Published var makeDefault = false', SHEET)
        self.assertIn('@Published var workedOutEnds = false', SHEET)
        self.assertIn('@Published var cutInner = false', SHEET)
        self.assertIn('Toggle("Play this edition by default", isOn: $model.makeDefault)', SHEET)
        self.assertIn('Toggle("Work out missing end times", isOn: $model.workedOutEnds)', SHEET)

    def test_the_built_in_preset_and_the_outermost_strategy_are_the_starting_point(self):
        self.assertIn('rule = EditionPreset.songs().rules', SHEET)
        self.assertIn('@Published var strategy = "outermost"', SHEET)

    def test_adding_is_one_undo_step_and_only_with_a_good_answer_for_what_is_chosen(self):
        self.assertIn('change("Generate Edition from Chapter Filter"', SHEET)
        self.assertRegex(SHEET, r'guard model\.current, let reply = model\.reply, reply\.edition != nil')
        self.assertIn('!reply.problems.contains { $0.isError }', SHEET)


class TheWorkerCall(unittest.TestCase):
    def test_the_preview_asks_the_worker_and_is_stopped_after_five_seconds(self):
        self.assertIn('mode: "--generate-edition"', SHEET)
        self.assertIn('static let giveUpAfter: UInt64 = 5', SHEET)
        self.assertIn('ChapterWorker.stop(owner: self)', SHEET)
        self.assertIn('This pattern took too long', SHEET)
        # Its own owner, so stopping a slow pattern never stops the editor's saves or checks.
        self.assertIn('owner: self)', SHEET)
        self.assertNotIn('owner: session', SHEET)

    def test_a_change_waits_400_ms_like_the_checks(self):
        self.assertRegex(SHEET, r'func refresh\(after milliseconds: UInt64 = 400\)')

    def test_the_sheet_never_writes_the_file(self):
        for forbidden in ('--save-chapters', 'replaceOriginal', 'FileManager', 'NSSavePanel'):
            self.assertNotIn(forbidden, SHEET)


class TypedValuesAndSize(unittest.TestCase):
    def test_typed_values_use_the_shared_focus_loss_rule(self):
        self.assertIn('TypedValueSetting.applyOnFocusLossKey', SHEET)
        self.assertIn('TypedValueSetting.onFocusLoss(typed: draft, stored: text, setting: applyOnFocusLoss)', SHEET)
        self.assertIn('.onExitCommand { draft = text; bad = false }', SHEET)

    def test_the_sheet_is_resizable_and_remembers_its_size(self):
        self.assertIn('.resizableSheet(minWidth:', SHEET)
        self.assertIn('autosaveName: "editionFilter"', SHEET)
        self.assertNotRegex(SHEET, r'\.frame\(width: \d+, height: \d+\)')


class WordsAndLabels(unittest.TestCase):
    def test_every_unusual_term_has_a_tooltip(self):
        for term in ('An edition is Matroska', 'regular expression', 'NFC normalisation', 'Skip type: the label',
                     'Depth: 1 is a top-level chapter', 'Outer one once', 'Always leave out', 'Plays at: where it starts'):
            self.assertIn(term, SHEET)
        self.assertGreaterEqual(SHEET.count('.help('), 25)

    def test_voiceover_gets_labels_for_the_controls_and_one_sentence_per_preview_row(self):
        self.assertGreaterEqual(SHEET.count('.accessibilityLabel('), 12)
        self.assertRegex(SHEET, r'\.accessibilityLabel\("Number \\\(row\.order\)')
        self.assertIn('Chapters that would play, in play order', SHEET)


class HooksInTheEditor(unittest.TestCase):
    def test_the_entry_is_in_the_edit_menu_and_the_right_click_menu_beside_generate_sub_chapters(self):
        self.assertRegex(EDITOR, r'CommandGroup\(after: \.undoRedo\) \{[^}]*Generate Edition from Chapter Filter…')
        context = EDITOR[EDITOR.index('Generate Sub-chapters…'):]
        self.assertIn('Generate Edition from Chapter Filter…', context[:900])
        self.assertIn('.sheet(item: $session.editionFilter)', EDITOR)
        self.assertIn('EditionFilterSheet(session: session, opening: opening)', EDITOR)

    def test_the_tree_shows_where_each_chapter_plays_for_ordered_sets_and_their_total(self):
        self.assertIn('orderedTimeline(of: number)', EDITOR)
        self.assertIn('Text("Plays at")', EDITOR)
        self.assertIn('" or more"', EDITOR)
        self.assertRegex(MODEL, r'func orderedTimeline\(of number: Int, resolve:')


if __name__ == '__main__':
    unittest.main()
