# Source-level checks of the "Generate Edition from Chapter Filter" sheet (#392 WP-4; D-136, D-237, D-239, D-240).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The sheet is Swift and the app was not launched, so no window was opened or clicked. What is checked here is the text
of src/EditionFilterSheet.swift and the hooks in src/ChapterEditor.swift: the safe defaults (play by default off, worked-out
ends off), the five-second guard, the shared rule for typed values, the menu entries, the extra column and the labels for
VoiceOver. The job and reply shapes are checked against the real worker in tests/test_chapter_editor_contract.py, and the
Undo step in tests/test_chapter_editor_session.py."""
# Path builds file paths; re is imported for pattern work; unittest is the test framework.
from pathlib import Path
import re
import unittest

# The Swift sources live in src/, one folder up from this tests/ folder; resolve() makes the path absolute first.
SRC = Path(__file__).resolve().parents[1] / 'src'
# Whole text of the sheet's Swift file; every test below searches this string, nothing is compiled or launched.
SHEET = (SRC / 'EditionFilterSheet.swift').read_text(encoding='utf-8')
# Text of the chapter editor, which holds the menu entries and the sheet hook.
EDITOR = (SRC / 'ChapterEditor.swift').read_text(encoding='utf-8')
# Text of the chapter model, which holds the ordered-timeline helper the tree uses.
MODEL = (SRC / 'ChapterModel.swift').read_text(encoding='utf-8')


# Protects the starting state of the sheet. A person opening it for the first time must not get a risky setting switched
# on by accident (a new default edition, guessed chapter ends), and adding the edition must be one Undo step that is only
# allowed when the worker gave a usable answer. A failure here means the sheet could change the file in a way nobody asked for.
class SafeDefaults(unittest.TestCase):
    # Scenario: only the Swift text is read. A failure means a risky option now starts switched on.
    def test_nothing_risky_is_on_until_the_person_turns_it_on(self):
        # D-240: the new set is not the default set; D-239: ends are not guessed without consent.
        # The "play by default" switch is declared with the value false.
        self.assertIn('@Published var makeDefault = false', SHEET)
        # Working out missing end times starts off.
        self.assertIn('@Published var workedOutEnds = false', SHEET)
        # Cutting inner chapters out starts off.
        self.assertIn('@Published var cutInner = false', SHEET)
        # The visible switch is bound to that same model value, so what is shown is what is stored.
        self.assertIn('Toggle("Play this edition by default", isOn: $model.makeDefault)', SHEET)
        # Same for the end-time switch.
        self.assertIn('Toggle("Work out missing end times", isOn: $model.workedOutEnds)', SHEET)

    # Scenario: only the Swift text is read. A failure means the sheet opens with a different filter or strategy than documented.
    def test_the_built_in_preset_and_the_outermost_strategy_are_the_starting_point(self):
        # The starting rules come from the built-in "songs" preset.
        self.assertIn('rule = EditionPreset.songs().rules', SHEET)
        # The overlap strategy starts as "outermost" (keep the enclosing chapter).
        self.assertIn('@Published var strategy = "outermost"', SHEET)

    # Scenario: only the Swift text is read. A failure means adding could be several Undo steps or could add a broken edition.
    def test_adding_is_one_undo_step_and_only_with_a_good_answer_for_what_is_chosen(self):
        # The add goes through the editor's change(...) helper, so it is a single named Undo step.
        self.assertIn('change("Generate Edition from Chapter Filter"', SHEET)
        # Adding needs a current choice, a worker reply, and an edition in that reply (guard-let exits early otherwise).
        self.assertRegex(SHEET, r'guard model\.current, let reply = model\.reply, reply\.edition != nil')
        # And no problem in the reply may be an error.
        self.assertIn('!reply.problems.contains { $0.isError }', SHEET)


# Protects how the sheet talks to the worker: the right job name, a five-second limit, its own owner token (so stopping a
# slow pattern cannot cancel the editor's saves), a 400 ms wait, and no way to write the file. A failure means a runaway
# pattern could freeze the sheet or the sheet could touch the file.
class TheWorkerCall(unittest.TestCase):
    # Scenario: only the Swift text is read. A failure means the preview is not bounded or is not the right job.
    def test_the_preview_asks_the_worker_and_is_stopped_after_five_seconds(self):
        # The preview runs the worker in its generate-edition mode.
        self.assertIn('mode: "--generate-edition"', SHEET)
        # The give-up time is a named constant of 5 seconds.
        self.assertIn('static let giveUpAfter: UInt64 = 5', SHEET)
        # A slow preview is stopped by calling the worker's stop for this sheet's own owner.
        self.assertIn('ChapterWorker.stop(owner: self)', SHEET)
        # The person is told in words why the preview stopped.
        self.assertIn('This pattern took too long', SHEET)
        # Its own owner, so stopping a slow pattern never stops the editor's saves or checks.
        # Positive check: the owner token is this sheet itself.
        self.assertIn('owner: self)', SHEET)
        # Negative check: the editor session's token must never be used here.
        self.assertNotIn('owner: session', SHEET)

    # Scenario: only the Swift text is read. A failure means the delay differs from the editor's checks, so typing could start many previews.
    def test_a_change_waits_400_ms_like_the_checks(self):
        # The refresh function defaults to waiting 400 milliseconds before it asks the worker.
        self.assertRegex(SHEET, r'func refresh\(after milliseconds: UInt64 = 400\)')

    # Scenario: a list of names that would mean saving or file access. A failure means the preview-only sheet gained a way to write.
    def test_the_sheet_never_writes_the_file(self):
        # Loop over each save-related name.
        for forbidden in ('--save-chapters', 'replaceOriginal', 'FileManager', 'NSSavePanel'):
            # Absence is the point: the sheet only previews and hands the result to the editor.
            self.assertNotIn(forbidden, SHEET)


# Protects the shared behaviour for typed numbers (apply when focus leaves, Escape restores) and the resizable sheet that
# remembers its size. A failure means this sheet would behave differently from every other sheet in the editor.
class TypedValuesAndSize(unittest.TestCase):
    # Scenario: only the Swift text is read. A failure means typed values apply at a different moment than elsewhere in the app.
    def test_typed_values_use_the_shared_focus_loss_rule(self):
        # The sheet reads the app-wide setting key.
        self.assertIn('TypedValueSetting.applyOnFocusLossKey', SHEET)
        # And uses the shared rule function rather than its own copy.
        self.assertIn('TypedValueSetting.onFocusLoss(typed: draft, stored: text, setting: applyOnFocusLoss)', SHEET)
        # Escape throws away the draft and clears the red "bad" flag.
        self.assertIn('.onExitCommand { draft = text; bad = false }', SHEET)

    # Scenario: only the Swift text is read. A failure means the sheet is fixed-size or forgets its size between openings.
    def test_the_sheet_is_resizable_and_remembers_its_size(self):
        # The shared resizable-sheet helper is used, with a minimum width.
        self.assertIn('.resizableSheet(minWidth:', SHEET)
        # A named autosave slot makes the size persist.
        self.assertIn('autosaveName: "editionFilter"', SHEET)
        # No hard-coded width-and-height frame may remain, as it would stop resizing.
        self.assertNotRegex(SHEET, r'\.frame\(width: \d+, height: \d+\)')


# Protects the explanatory text: tooltips for unusual terms and VoiceOver labels. A failure means a person who does not
# know the jargon, or who uses a screen reader, loses the help the design promised.
class WordsAndLabels(unittest.TestCase):
    # Scenario: a list of key phrases. A failure means a term lost its tooltip or the tooltips were stripped out.
    def test_every_unusual_term_has_a_tooltip(self):
        # Loop over one phrase per hard term (edition, regex, NFC, skip type, depth and so on).
        for term in ('An edition is Matroska', 'regular expression', 'NFC normalisation', 'Skip type: the label',
                     'Depth: 1 is a top-level chapter', 'Outer one once', 'Always leave out', 'Plays at: where it starts'):
            # Each explaining phrase must still be in the sheet text.
            self.assertIn(term, SHEET)
        # Roughly one tooltip per control: at least 25 .help( modifiers.
        self.assertGreaterEqual(SHEET.count('.help('), 25)

    # Scenario: only the Swift text is read. A failure means VoiceOver users hear unlabelled controls or unreadable preview rows.
    def test_voiceover_gets_labels_for_the_controls_and_one_sentence_per_preview_row(self):
        # At least 12 accessibility labels cover the controls.
        self.assertGreaterEqual(SHEET.count('.accessibilityLabel('), 12)
        # Each preview row is spoken as one sentence starting with its play-order number.
        self.assertRegex(SHEET, r'\.accessibilityLabel\("Number \\\(row\.order\)')
        # The preview list itself has a spoken name.
        self.assertIn('Chapters that would play, in play order', SHEET)


# Protects the two entry points in the editor and the extra "Plays at" column: a failure means the sheet cannot be reached
# from the Edit menu or the right-click menu, or the tree no longer shows where each chapter plays in an ordered set.
class HooksInTheEditor(unittest.TestCase):
    # Scenario: only the editor Swift text is read. A failure means the menu entry or the sheet hook is missing.
    def test_the_entry_is_in_the_edit_menu_and_the_right_click_menu_beside_generate_sub_chapters(self):
        # The Edit menu command group (placed after Undo/Redo) contains the entry; [^}]* stays inside the group's braces.
        self.assertRegex(EDITOR, r'CommandGroup\(after: \.undoRedo\) \{[^}]*Generate Edition from Chapter Filter…')
        # Take the text from the sub-chapters entry onward: the right-click menu holds the two entries side by side.
        context = EDITOR[EDITOR.index('Generate Sub-chapters…'):]
        # The new entry must follow within 900 characters, i.e. be a neighbour, not somewhere else.
        self.assertIn('Generate Edition from Chapter Filter…', context[:900])
        # The sheet is presented from the session's editionFilter value.
        self.assertIn('.sheet(item: $session.editionFilter)', EDITOR)
        # And the sheet is built with the session and the opening request.
        self.assertIn('EditionFilterSheet(session: session, opening: opening)', EDITOR)

    # Scenario: the editor and model Swift text. A failure means the tree lost the column showing where chapters play.
    def test_the_tree_shows_where_each_chapter_plays_for_ordered_sets_and_their_total(self):
        # The tree asks the ordered timeline for each chapter number.
        self.assertIn('orderedTimeline(of: number)', EDITOR)
        # The column heading text.
        self.assertIn('Text("Plays at")', EDITOR)
        # The total is shown with an "or more" suffix when some ends are unknown.
        self.assertIn('" or more"', EDITOR)
        # The model provides the function the editor calls.
        self.assertRegex(MODEL, r'func orderedTimeline\(of number: Int, resolve:')


if __name__ == '__main__':
    unittest.main()
