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

    # Scenario: the build compiles the file.
    def test_built_in(self):
        self.assertIn('"$apple_src/OptionDefaults.swift"', BUILD)


if __name__ == '__main__':
    unittest.main()
