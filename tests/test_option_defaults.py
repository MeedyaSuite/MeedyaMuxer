# What each option starts as: Settings, else the built-in value (D-518, D-519).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A compiled check of src/apple/OptionDefaults.swift with an in-memory settings store, and source rules that keep QueueOptions and
the new-batch reset reading from it. The app is not launched and no preference is written."""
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
OPTIONS = (ROOT / 'src' / 'apple' / 'QueueOptions.swift').read_text(encoding='utf-8')
DEFAULTS = (ROOT / 'src' / 'apple' / 'OptionDefaults.swift').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class DefaultsProgram(unittest.TestCase):
    # Scenario: build the defaults with their fixed cases and run them against a dictionary.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'option-defaults-check'
            apple = ROOT / 'src' / 'apple'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(apple / 'OptionResolver.swift'),
                 str(apple / 'OptionDefaults.swift'), str(apple / 'SettingsStore.swift'),
                 str(ROOT / 'tests' / 'option_defaults_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class AppUsesTheDefaults(unittest.TestCase):
    # Scenario: QueueOptions starts every settings-backed option from OptionDefaults, not from its own copy of the key.
    def test_queue_options_start_from_the_defaults(self):
        for name in ('keepSubtitles', 'cea608', 'cea708', 'renameVideo', 'renameAudio', 'renameSubtitles', 'trashSource',
                     'replaceSameFormat'):
            self.assertIn(f'OptionDefaults.live.{name}', OPTIONS)
        self.assertNotIn('UserDefaults.standard.bool(forKey: TrackTitleDefaults', OPTIONS)

    # Scenario: the keys Settings already wrote are unchanged (a changed key would silently lose a person's saved choice).
    def test_existing_keys_are_unchanged(self):
        for literal in ('keepSubtitlesByDefault', 'createCEA608ByDefault', 'createCEA708ByDefault', 'renameVideoTitles',
                        'renameAudioTitles', 'renameSubtitleTitles', 'trashSourceAfterExportByDefault'):
            self.assertIn(f'"{literal}"', DEFAULTS)
        self.assertIn('static let trashSourceKey = OptionDefaults.trashSourceKey', APP)
        self.assertIn('static let keep = OptionDefaults.keepSubtitlesKey', APP)

    # Scenario: replacing same-format sources is off by default (D-519).
    def test_replacing_is_off_by_default(self):
        self.assertIn('flag(Self.replaceSameFormatKey, builtIn: false)', DEFAULTS)
        self.assertIn('var overwrite = OptionDefaults.live.replaceSameFormat', OPTIONS)

    # Scenario (D-525): a fresh batch no longer resets the person's Batch Defaults from Settings, so choices survive queueing; only
    # the two choices that move or replace originals start from Settings again.
    def test_fresh_batch_keeps_the_choices_but_not_trash_or_replace(self):
        start = APP.index('// Starting a fresh batch. The person')
        block = APP[start:APP.index('// List the new files now', start)]
        self.assertIn('chosen.trashSourceAfterExport = defaults.trashSource', block)
        self.assertIn('chosen.overwrite = defaults.replaceSameFormat', block)
        # Untouched choices follow Settings again; the person's own changes are laid over them, and none of it is remembered.
        self.assertIn('chosen.refreshFromSettings()', block)
        self.assertIn('setOptionsQuietly', block)
        for name in ('renameVideo', 'cea608', 'includeSubtitles', 'measureEveryScene'):
            self.assertNotIn(f'chosen.{name} =', block)
        self.assertIn('var measureEveryScene: Bool { flag(Self.measureEveryKey, builtIn: false) }', DEFAULTS)

    # Scenario: the build compiles the file.
    def test_built_in(self):
        self.assertIn('"$apple_src/OptionDefaults.swift"', BUILD)


if __name__ == '__main__':
    unittest.main()


class SettingsAreFrozenWithTheJob(unittest.TestCase):
    # Scenario: a job copies the Settings the worker reads when it is added and gives that copy back when it runs, so a Settings
    # change cannot alter a waiting job (D-518). A failure means a waiting job could change under the person.
    def test_a_job_freezes_and_replays_the_settings(self):
        self.assertIn('var frozenSettings: [String: String]? = Workflow.settingsEnvironment()', APP)
        self.assertIn('audio: job.frozenAudio, frozen: OlderQueue.settings(job.frozenSettings, live: Self.settingsEnvironment()))', APP)
        self.assertIn('environment.merge(frozen ?? Self.settingsEnvironment())', APP)
        self.assertIn('frozenEnvironment: frozenSettings)', APP)
        self.assertIn('frozenSettings: record.frozenEnvironment', APP)

    # Scenario: the worker's Settings switches are all in the one frozen list, not read again when the job runs.
    def test_no_settings_switch_is_read_outside_the_frozen_list(self):
        start = APP.index('func workerEnvironment(protectUnchecked')
        body = APP[start:APP.index('\n    }\n', start)]
        for name in ('MEEDYA_WEB_OPTIMISED', 'MEEDYA_CEA_DEFAULTS', 'MEEDYA_TITLE_DEFAULTS', 'MEEDYA_FDK_VBR'):
            self.assertNotIn(name, body)
            self.assertIn(name, APP[APP.index('static func settingsEnvironment()'):start])


class ReplaceSameFormatSetting(unittest.TestCase):
    # Scenario: Settings, Remuxing has a switch for replacing same-format sources, off until turned on (D-519).
    def test_settings_toggle_exists_and_defaults_off(self):
        self.assertIn('@AppStorage(OptionDefaults.replaceSameFormatKey) private var replaceSameFormat = false', APP)
        self.assertIn('Toggle(OptionText.replaceSources.title, isOn: $replaceSameFormat)', APP)

    # Scenario: the rules' own default matches, and an audio output still never trashes its original (D-030).
    def test_rules_default_and_audio_exclusion(self):
        rules = (ROOT / 'src' / 'apple' / 'OptionApplicability.swift').read_text(encoding='utf-8')
        self.assertIn('var overwrite = false // default off (D-519)', rules)
        self.assertIn('if isAudio || facts.copiesWhole(choice.format)', rules)

    # Scenario: MusicBrainz is a limit (D-548): the job sends a music lookup only while the Settings tick is on.
    def test_music_lookup_is_limited_by_the_settings_tick(self):
        self.assertIn('selected.isAudio ? selected.musicLookup && CatalogChoices.musicBrainzOn(in: UserDefaults.standard)', APP)
        rules = (ROOT / 'src' / 'apple' / 'OptionApplicability.swift').read_text(encoding='utf-8')
        self.assertIn('if !facts.musicBrainzOn { return .doesNotApply(musicLookupOff) }', rules)
