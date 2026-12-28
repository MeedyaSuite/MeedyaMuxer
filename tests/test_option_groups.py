# The Batch Defaults groups and remembered choices (D-524, D-525).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A compiled check of src/apple/OptionGroups.swift with an in-memory settings store, and source rules that keep the panel, the
remembered choices and the reset in `enqueue` as D-524 and D-525 say. The app is not launched and no preference is written."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APP = app_source()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
CONTROLS = (ROOT / 'src' / 'apple' / 'OptionControls.swift').read_text(encoding='utf-8')
OPTIONS = (ROOT / 'src' / 'apple' / 'QueueOptions.swift').read_text(encoding='utf-8')
MAIN = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class GroupsProgram(unittest.TestCase):
    # Scenario: build the groups and the memory with their fixed cases and run them against a dictionary.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'option-groups-check'
            apple = ROOT / 'src' / 'apple'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(apple / 'OptionGroups.swift'),
                 str(apple / 'SettingsStore.swift'), str(ROOT / 'tests' / 'option_groups_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class TheFieldListsAgree(unittest.TestCase):
    # Scenario: every name in the flag table is an option the resolver knows, and every heading member is in the table, so a
    # choice cannot be added to one list and forgotten in another.
    def test_flag_names_are_field_names_and_members_are_flags(self):
        table = OPTIONS[OPTIONS.index('static let flagPaths'):OPTIONS.index('/// These options as a BatchChoices value')]
        flags = re.findall(r'\("(\w+)", \\\.\w+\)', table)
        fields = re.findall(r'OptionField\("(\w+)"', OPTIONS)
        self.assertEqual(len(flags), len(set(flags)))
        for name in flags:
            self.assertIn(name, fields)
        groups = (ROOT / 'src' / 'apple' / 'OptionGroups.swift').read_text(encoding='utf-8')
        for members in re.findall(r'return \[((?:"\w+"(?:, )?)+)\]', groups):
            for name in re.findall(r'"(\w+)"', members):
                self.assertIn(name, flags)

    # Scenario: the audio options come in the right order: AAC is applied before the audio-changes choice it switches on.
    def test_aac_before_audio_changes(self):
        table = OPTIONS[OPTIONS.index('static let flagPaths'):]
        self.assertLess(table.index('("aac"'), table.index('("audioChanges"'))


class PanelAndMemory(unittest.TestCase):
    # Scenario: the Batch Defaults panel shows the groups; the per-file editor keeps the two columns (D-524).
    def test_panel_is_grouped_and_editor_is_not(self):
        self.assertIn('grouped: true, differing: workflow.batchChoicesDifferingFromSettings', MAIN)
        self.assertIn('var grouped = false', CONTROLS)
        self.assertIn('DisclosureGroup(isExpanded: openBinding(group))', CONTROLS)
        self.assertIn('groupSummary(group)', CONTROLS)
        self.assertNotIn('grouped: true', (ROOT / 'src' / 'apple' / 'FileOptionsEditor.swift').read_text(encoding='utf-8'))

    # Scenario: the window opens larger the first time (D-524).
    def test_larger_first_window(self):
        self.assertIn('.defaultSize(width: 820, height: 780)', MAIN)

    # Scenario: the choices are remembered as they change and loaded at the start (D-525).
    def test_choices_are_remembered_and_loaded(self):
        self.assertIn('@Published var options = QueueOptions.startingBatch()', MAIN)
        # Only what the person changed is remembered, never the whole set and never the app's own assignments (D-518).
        self.assertIn('BatchMemory.live.recordChanges(from: oldValue.batchChoices, to: options.batchChoices)', MAIN)
        self.assertIn('if !rememberingPaused', MAIN)
        self.assertNotIn('BatchMemory.live.remember(options.batchChoices)', MAIN)

    # Scenario: replacing and trashing originals are never remembered, never applied from memory and start from Settings (D-525).
    def test_trash_and_replace_are_never_remembered(self):
        groups = (ROOT / 'src' / 'apple' / 'OptionGroups.swift').read_text(encoding='utf-8')
        self.assertIn('neverRemembered: Set<String> = ["overwrite", "trashSourceAfterExport"]', groups)
        self.assertIn('where !BatchMemory.neverRemembered.contains(entry.name)', OPTIONS)
        block = MAIN[MAIN.index('// Starting a fresh batch. The person'):]
        block = block[:block.index('// List the new files now')]
        self.assertIn('defaults.trashSource', block)
        self.assertIn('chosen.refreshFromSettings()', block)
        self.assertIn('defaults.replaceSameFormat', block)

    # Scenario: the choices survive queueing, so the old reset block is gone (D-525).
    def test_enqueue_no_longer_resets_the_choices(self):
        self.assertNotIn('// Starting a fresh batch: reset options from Settings.', MAIN)
        self.assertNotIn('options.includeSubtitles = defaults.keepSubtitles', MAIN)

    # Scenario: the two buttons exist and act on the Workflow (D-525).
    def test_save_and_reset_buttons(self):
        self.assertIn('Button("Save as My Defaults") { workflow.saveMyDefaults() }', MAIN)
        self.assertIn('Button("Reset") { workflow.resetBatchDefaults() }', MAIN)
        self.assertIn('func resetBatchDefaults() { let fresh = QueueOptions.resetBatch(); setOptionsQuietly { $0 = fresh } }', MAIN)

    # Scenario: the build compiles the file.
    def test_built_in(self):
        self.assertIn('"$apple_src/OptionGroups.swift"', BUILD)


if __name__ == '__main__':
    unittest.main()


class SharedOptionLayout(unittest.TestCase):
    """Every group uses one layout helper, so ticks, labels and 'i' buttons line up the same way in each (build 102 report)."""

    def test_every_row_uses_the_shared_helpers(self):
        hdr = (ROOT / 'src' / 'apple' / 'HDRToggles.swift').read_text(encoding='utf-8')
        self.assertIn('OptionRowLine(', CONTROLS)
        self.assertIn('OptionRowLine(', hdr)
        # The group content is one OptionGrid, and no hand-made indent of 16 is left.
        self.assertIn('OptionGrid { body }', CONTROLS)
        self.assertNotIn('.padding(.leading, 16)', CONTROLS)
        # No loose tick-plus-'i' row built by hand.
        self.assertNotIn('HStack(spacing: 6) {\n                Toggle', CONTROLS)
        self.assertNotIn('HStack(spacing: 6) {\n            Toggle', hdr)

    def test_scope_wording(self):
        self.assertIn('OptionGroup.scopeLine(', MAIN)
        self.assertNotIn('use these defaults', MAIN)

    def test_blocks_keep_children_with_their_parent(self):
        # The grid places whole blocks; a parent and its sub-options are wrapped in one VStack in every group.
        self.assertIn('struct OptionGrid: Layout', (ROOT / 'src' / 'apple' / 'OptionColumns.swift').read_text(encoding='utf-8'))
        self.assertIn('The parent and its caption options are one block', CONTROLS)
        self.assertIn('The package option and the ones that depend on it are one block', CONTROLS)
