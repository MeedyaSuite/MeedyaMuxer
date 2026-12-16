# Source-level checks of the "Suggest Chapters" sheet and the Credits page's bundled-tools section (#294, #531; D-264 to D-272, D-338, D-339).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The sheet is Swift and the app was not launched, so no window was opened or clicked. What is checked here is the text of
src/apple/SuggestChaptersSheet.swift, the hooks in src/apple/ChapterEditor.swift and src/apple/MacRemuxHelperApp.swift, and the Credits text in
src/apple/CatalogSettings.swift: the safe defaults, the one-Undo add, Cancel stopping the worker, the four ways in, the overlap
sentence, the FDK line that only shows when the encoder file is in the app, and the absence of any network code. The
rules themselves are run in Swift by tests/test_chapter_editor_session.py (mode "suggest"), and the worker's answers by
tests/test_chapter_suggest_commands.py."""
# re finds the settings in the Swift text; Path builds file paths; sys makes src/ importable; unittest is the framework.
import re
import sys
import unittest
from pathlib import Path

# The Swift and Python sources live in src/, one folder up from this tests/ folder.
SRC = Path(__file__).resolve().parents[1] / 'src'
# So the worker's DEFAULTS can be imported for the comparison below.
sys.path.insert(0, str(SRC / 'engine'))
# The worker's defaults, which the sheet's defaults must equal (D-268).
from chapter_suggest import DEFAULTS
# Text of the sheet's Swift file.
SHEET = (SRC / 'apple' / 'SuggestChaptersSheet.swift').read_text(encoding='utf-8')
# Text of the chapter editor, which holds the four ways in.
EDITOR = (SRC / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
# Text of the app file, which holds the Settings page.
APP = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# Text of the catalog settings file, which holds the Credits page.
CREDITS = (SRC / 'apple' / 'CatalogSettings.swift').read_text(encoding='utf-8')


# Reads the Swift `static let defaults = SuggestSettings(...)` call into a dictionary of Python values.
# Output: {name: value}; nil becomes None, arrays of strings become lists, numbers become int or float.
def swift_defaults():
    # The text between the opening bracket of the call and its closing bracket.
    body = SHEET.split('static let defaults = SuggestSettings(', 1)[1].split('\n\n', 1)[0].rsplit(')', 1)[0]
    # Each "name: value" pair; the value ends at the next ", name:" or the end.
    found = {}
    # The regex splits on commas that are followed by a name and a colon (so commas inside the sources list stay).
    for pair in re.split(r',\s*(?=[a-zA-Z]+:)', body.replace('\n', ' ')):
        # Name and value text.
        name, value = [part.strip() for part in pair.split(':', 1)]
        # Turn the Swift literal into a Python value.
        if value == 'nil':
            found[name] = None
        elif value in ('true', 'false'):
            found[name] = value == 'true'
        elif value.startswith('['):
            found[name] = re.findall(r'"([^"]*)"', value)
        elif value.startswith('"'):
            found[name] = value.strip('"')
        else:
            found[name] = float(value) if '.' in value else int(value)
    # The dictionary of defaults.
    return found


# Protects the simple view (D-343, D-345): "How many chapters" is always shown, the tuning sits behind Advanced in the sheet and in
# Settings, and no setting was lost on the way. A failure means a setting cannot be reached any more or sits in the wrong view.
class SimpleView(unittest.TestCase):
    # Scenario: the sheet text, split at the Advanced group. Everything tuned is after it; the three plain boxes are before it.
    def test_the_tuning_is_behind_advanced_and_every_setting_is_still_there(self):
        # The sheet's body, from the start of the settings column to Reset to Defaults.
        body = SHEET.split('GroupBox("How many chapters")', 1)[1].split('Button("Reset to Defaults")', 1)[0]
        plain, advanced = body.split('DisclosureGroup("Advanced")', 1)
        # The plain part holds only the step choice.
        self.assertIn('Fewer', plain)
        self.assertNotIn('Slider', plain)
        # Every tuned setting is in the Advanced part.
        for name in ('sensitivity', 'gapSceneSeconds', 'gapSilenceSeconds', 'silenceDb', 'silenceSeconds', 'blackSeconds',
                     'blackPercent', 'leadInSeconds', 'edgeSeconds', 'showWeak', 'aboutCount', 'pattern'):
            self.assertIn('settings.' + name, advanced, name)
        # The sources, the regular marks and the Keep/Replace choice stay in view.
        self.assertIn('every', SHEET.split('GroupBox("How many chapters")', 1)[0])
        self.assertIn('Chapters already there', SHEET)

    # Scenario: the Settings page group has the same split, with the flash distance and the new edge setting under Advanced.
    def test_the_settings_page_has_the_same_split(self):
        group = SHEET.split('struct SuggestChaptersSettingsGroup', 1)[1]
        plain, advanced = group.split('DisclosureGroup("Advanced")', 1)
        self.assertIn('How many chapters', plain)
        for name in ('flashDistance', 'edgeSeconds', 'sensitivity', 'gapSceneSeconds', 'gapSilenceSeconds'):
            self.assertIn(name, advanced, name)


# Protects the safe starting state: the sheet starts from the same defaults as the worker, the weaker suggestions start
# hidden, and existing chapters are kept unless the person chooses Replace. A failure means the sheet could suggest or
# change something the person did not ask for.
class SafeDefaults(unittest.TestCase):
    # Scenario: the sheet's defaults against the worker's DEFAULTS. A failure means a setting starts at a different value
    # in the app than in the worker, so "Reset to Defaults" would not match what the worker does with no settings.
    def test_the_sheet_defaults_equal_the_workers_defaults(self):
        # The values the app sends.
        mine = swift_defaults()
        # Every setting the sheet edits must equal the worker's default (the worker has extra ones the sheet does not edit).
        for name, value in mine.items():
            # Unlisted names are a typo.
            self.assertIn(name, DEFAULTS, name)
            # Equal values (None for the options that are off).
            self.assertEqual(value, DEFAULTS[name], name)

    # Scenario: Show weaker suggestions and Replace. A failure means weaker suggestions show by default or Replace is the default.
    def test_weaker_suggestions_are_hidden_and_the_chapters_already_there_are_kept(self):
        # The default for weaker suggestions is off.
        self.assertFalse(swift_defaults()['showWeak'])
        # The model keeps existing chapters unless Replace is chosen.
        self.assertIn('@Published var replaces = false', SHEET)
        # The send to the worker names the mode from that switch.
        self.assertIn('mode: replaces ? "replace" : "keep"', SHEET)
        # The picker offers Keep first.
        self.assertIn('Text("Keep them").tag(false)', SHEET)

    # Scenario: the way the sheet describes Replace. A failure means a person could remove chapters without being told how many.
    def test_replace_says_how_many_chapters_it_removes(self):
        # The footer sentence for Replace.
        self.assertIn('Replace removes \\(model.removedCount) chapters.', SHEET)


# Protects the promise that adding is one Undo step and Cancel changes nothing (D-264, D-265).
class AddingAndCancelling(unittest.TestCase):
    # Scenario: the add goes through the editor's one `change` call and is named for the count. A failure means two Undo
    # steps, or an Undo menu line that does not say what it undoes.
    def test_adding_is_one_change_call_named_for_the_count(self):
        # The session's add function exists once.
        self.assertEqual(SHEET.count('func addSuggestedChapters('), 1)
        # It makes its change through `change(`, which is one undo step; it never calls undo grouping itself.
        body = SHEET.split('func addSuggestedChapters(', 1)[1].split('\n}\n', 1)[0]
        # Only `change(` calls change the list (the two branches differ only in the selection).
        self.assertEqual(body.count('change('), 2)
        # The name is the one from the rules.
        self.assertIn('SuggestRules.undoName(count)', body)
        # The name says "Add N Suggested Chapters".
        self.assertIn('"Add \\(count) Suggested Chapters"', SHEET)

    # Scenario: Cancel and closing. A failure means a worker keeps running behind a closed sheet or Cancel changes the list.
    def test_cancel_stops_the_worker_and_changes_nothing(self):
        # The Cancel function stops the model, then closes, and does not touch the session.
        cancel = SHEET.split('private func cancel() {', 1)[1].split('\n    }\n', 1)[0]
        # It stops the worker.
        self.assertIn('model.stop()', cancel)
        # It closes the sheet.
        self.assertIn('close()', cancel)
        # It never adds anything.
        self.assertNotIn('addSuggestedChapters', cancel)
        # Escape is Cancel.
        self.assertIn('Button("Cancel", action: cancel).keyboardShortcut(.cancelAction)', SHEET)
        # Closing by any other way also stops it.
        self.assertIn('.onDisappear { model.stop() }', SHEET)
        # The model's stop ends the worker and deletes the sheet's picture folder.
        stop = SHEET.split('func stop() {', 1)[1].split('\n    }\n', 1)[0]
        self.assertIn('ChapterWorker.stop(owner: self)', stop)
        self.assertIn('removeItem(at: previewFolder)', stop)

    # Scenario: the picture preview. A failure means previews could be attached to chapters or left behind on disk.
    def test_the_preview_picture_is_kept_only_in_the_sheets_own_folder(self):
        # It uses the picture command with the sheet's own folder, and never the editor's picture folder.
        self.assertIn('pictureFolder: self.previewFolder.path', SHEET)
        # The editor's folder is used in exactly one place, the Add job that gives NEW chapters their pictures (D-344, build 84 P12).
        self.assertEqual(SHEET.count('session.pictureFolder'), 1)
        self.assertIn('pictureFolder: withPictures ? session.pictureFolder.path : nil', SHEET)
        # Nothing in the preview code sets a chapter's picture.
        self.assertNotIn('setPicture', SHEET)

    # Scenario: the sentence before Add when existing ends move (owner's ruling). A failure means a person is not told.
    def test_the_sheet_says_before_add_that_existing_ends_move(self):
        # The wording, exactly.
        self.assertIn('ends move to the start of the next chapter.', SHEET)
        # The footer shows it from the count the model works out.
        self.assertIn('SuggestRules.endsSentence(model.endsMoving)', SHEET)


# Protects the fixes from the review of build 83: Select All, typed numbers, regular marks, closing and sub-chapter limits.
class ReviewFixes(unittest.TestCase):
    # Scenario: Select All. A failure means chapters that already exist would be ticked again.
    def test_select_all_leaves_chapters_that_already_exist_unticked(self):
        # The filter on alreadyChapter is in selectAll; in Replace mode (#534) those rows are ticked too, as Replace removes them.
        self.assertIn('filter { replaces || !$0.alreadyChapter }', SHEET)

    # Scenario: typed numbers. A failure means "inf", "nan" or 1e19 could still crash a whole-number conversion.
    def test_typed_numbers_go_through_the_safe_rule(self):
        # The box reads through the rule and the whole-number helper; no bare Int( of a typed value remains.
        self.assertIn('SuggestRules.number(from: $0, in: range)', SHEET)
        self.assertIn('SuggestRules.whole($0)', SHEET)
        self.assertNotIn('$0.map { Int($0) }', SHEET)
        self.assertNotIn('String(Int($0))', SHEET)

    # Scenario: regular marks. A failure means every-N and equal parts would do nothing.
    def test_the_every_source_is_added_when_a_regular_setting_is_set(self):
        # The model adds "every" before it asks.
        self.assertIn('sent.sources.append("every")', SHEET)
        self.assertIn('sent.everyMinutes != nil || sent.everyParts != nil', SHEET)

    # Scenario: closing. A failure means a closed sheet could still start work or apply an Add.
    def test_a_closed_sheet_starts_and_applies_nothing(self):
        # The flag is set first thing in stop().
        self.assertIn('func stop() {\n        closed = true', SHEET)
        # The three awaiting functions check it after their awaits.
        self.assertIn('guard !closed, !Task.isCancelled else { return false }', SHEET)
        self.assertIn('guard !closed, !Task.isCancelled else { return }', SHEET)
        self.assertIn('guard !closed, canAdd', SHEET)
        self.assertIn('!self.closed', SHEET)

    # Scenario: a refresh with two rows at one time. A failure means the model could trap on a duplicate key.
    def test_the_model_does_not_trap_on_two_rows_at_one_time(self):
        # The dictionary of earlier rows uses the forgiving form.
        self.assertIn('Dictionary((reply?.rows ?? []).map { ($0.ns, $0) }, uniquingKeysWith:', SHEET)
        self.assertNotIn('uniqueKeysWithValues', SHEET)

    # Scenario: sub-chapters. A failure means they could be suggested or ended outside their parent.
    def test_sub_chapters_use_the_parents_times(self):
        # The suggest job is limited to the parent's start and end.
        self.assertIn('sent.rangeStartNs = parent.start.knownNanoseconds', SHEET)
        self.assertIn('sent.rangeEndNs = parent.end?.knownNanoseconds', SHEET)
        # The add ends at the parent's end, not the file's length.
        self.assertIn('endNs = document.chapter(at: path)?.end?.knownNanoseconds', SHEET)


# Protects the four ways into the sheet and the Settings group.
class WaysIn(unittest.TestCase):
    # Scenario: the editor's menus, toolbar and empty-list note. A failure means one of the four ways in is missing.
    def test_four_ways_in(self):
        # Right-click and Edit menu share one content view.
        self.assertIn('Button("Suggest Chapters…") { session.suggest = SuggestOpening(selection: path) }', EDITOR)
        # The menu-bar Chapters menu.
        self.assertIn('Button("Suggest Chapters…") { actions?.suggestChapters() }.disabled(actions?.canSuggest != true)', EDITOR)
        # The toolbar button beside Add Chapter at Player Position.
        self.assertIn('Button("Suggest Chapters…") { session.suggest = SuggestOpening(selection: session.selection) }', EDITOR)
        # The empty-list sentence's button.
        self.assertIn('Button("Suggest Chapters…") { session.suggest = SuggestOpening(selection: nil) }', EDITOR)
        # The sheet is presented from the session's property.
        self.assertIn('.sheet(item: $session.suggest)', EDITOR)

    # Scenario: when the entries are greyed. A failure means the sheet could open on a locked, busy or unread file.
    def test_the_entries_are_only_offered_when_the_list_is_loaded_and_idle(self):
        # The one rule behind every entry.
        self.assertIn('var canSuggest: Bool { loaded && !locked && !busy && info != nil }', EDITOR)
        # The menu bar and the menus all read it.
        self.assertIn('actions.canSuggest = session.canSuggest', EDITOR)
        # And Add itself needs an idle, unlocked session.
        self.assertIn('!session.locked', SHEET)

    # Scenario: Settings. A failure means the group, its advanced flash distance, or Reset and Clear are missing.
    def test_the_settings_group_has_advanced_reset_and_clear(self):
        # The group is on the Chapters settings page.
        self.assertIn('SuggestChaptersSettingsGroup()', APP)
        # Its parts.
        self.assertIn('DisclosureGroup("Advanced")', SHEET)
        self.assertIn('Button("Reset to Defaults")', SHEET)
        self.assertIn('Button("Clear Analysis Cache")', SHEET)
        # Clear goes through the worker's clear action.
        self.assertIn('SuggestClearJob(cache:', SHEET)


# Protects D-272: nothing in the sheet makes a network request.
class NoNetwork(unittest.TestCase):
    # Scenario: the sheet's Swift text. A failure means a network type crept into the Suggest Chapters code.
    def test_no_network_types_in_the_sheet(self):
        # The same names the local-only test looks for in the worker side.
        for word in ('URLSession', 'NWConnection', 'NWListener', 'CFNetwork', 'NSURLConnection', 'URLRequest', 'WebKit', 'import Network'):
            # Not in the file.
            self.assertNotIn(word, SHEET, word)


# Protects the Credits page's bundled-tools section and the FDK line (D-339, #531).
class Credits(unittest.TestCase):
    # Scenario: the list of tools. A failure means a bundled tool is not credited with its notices folder.
    def test_every_bundled_tool_is_named_with_its_notices_folder(self):
        # The five tools named in D-339, each with the folder the build script creates for it.
        for name, folder in (('MKVToolNix', 'MKVToolNix Notices'), ('MediaInfo', 'MediaInfo Notices'),
                             ('IAMF reference decoder', 'IAMF Decoder Notices'), ('HDR tools', 'HDR Tool Notices'),
                             ('Auro-3D detection', 'Auro-3D Detection Notices')):
            # The tool and its folder are in the Credits list.
            self.assertIn(f'name: "{name}', CREDITS, name)
            self.assertIn(f'notices: "{folder}"', CREDITS, folder)
        # The licence wording comes from the notices files.
        self.assertIn('BSD-2-Clause. This product uses MediaInfo library, Copyright (c) 2002-2025 MediaArea.net SARL.', CREDITS)
        self.assertIn('licence: "MIT", notices: "HDR Tool Notices"', CREDITS)
        self.assertIn('BSD-3-Clause-Clear, with the AOM patent licences, and others', CREDITS)
        self.assertIn('GPL-2.0-or-later (Qt Core: LGPL-3.0)', CREDITS)
        # The page has the "Bundled tools" heading and shows each tool's licence and notices folder.
        self.assertIn('Text("Bundled tools")', CREDITS)
        self.assertIn('Licence and notices: the \\(tool.notices) folder', CREDITS)

    # Scenario: the build script makes each notices folder named in the Credits. A failure means Credits points at a folder
    # that the app does not contain.
    def test_the_notices_folders_are_made_by_the_build_script(self):
        # The build script's text.
        build = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text(encoding='utf-8')
        # Each folder name appears in it.
        for folder in ('MKVToolNix Notices', 'MediaInfo Notices', 'IAMF Decoder Notices', 'HDR Tool Notices', 'Auro-3D Detection Notices'):
            self.assertIn(folder, build, folder)

    # Scenario: the FDK line. A failure means the standard build could show the Plus-only line, or the Plus build would
    # not show it. The line is shown only when Contents/MacOS/ffmpeg-fdk really exists in the app bundle.
    def test_the_fdk_line_depends_on_the_encoder_file_in_the_app(self):
        # The file the check looks for is the one the build script copies in.
        self.assertIn('static let fdkFile = "Contents/MacOS/ffmpeg-fdk"', CREDITS)
        # The check is a real file test on the app bundle, not a setting.
        self.assertIn('fileExists(atPath: bundle.appendingPathComponent(fdkFile).path)', CREDITS)
        # The page shows the line only inside that check.
        self.assertIn('if BundledTool.hasFDK() {\n                Text(BundledTool.fdkLine)', CREDITS)
        # The line is marked as the private Plus build and says it must not be shared.
        self.assertIn('This copy contains Fraunhofer FDK AAC for internal testing. It must not be distributed.', CREDITS)
        self.assertNotIn('MeedyaMuxer Plus', CREDITS.split('static let fdkLine', 1)[1].split('\n', 1)[0])
        # The build script copies the same file name into the app.
        build = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('Contents/MacOS/ffmpeg-fdk', build)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()

class ReadMeedyametaSwitchTests(unittest.TestCase):
    # Scenario (#566): the "Read .meedyameta files beside media" switch exists, uses the existing key, is on when nothing is
    # saved, and sits just above the "Keep a summary" switch.
    def test_the_read_switch_exists_and_defaults_on(self):
        self.assertIn('Toggle("Read .meedyameta files beside media"', SHEET)
        self.assertIn('SuggestSummaryChoice.readKey', SHEET)
        self.assertIn('static let readKey = "ReadMeedyametaBesideMedia"', SHEET)
        self.assertIn('?? true }', SHEET[SHEET.index('static func reads'):][:200])
        self.assertLess(SHEET.index('Toggle("Read .meedyameta files beside media"'),
                        SHEET.index('Toggle("Keep a summary of the analysis'))

