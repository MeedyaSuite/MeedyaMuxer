# One rule for which value an option has: file, then Batch Defaults, then Settings, then built-in (D-518, D-548).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A compiled check of the pure resolver in src/apple/OptionResolver.swift, and source rules that keep the app using it: no copy
of the old "file's own options, else the batch" line may come back, every option is in the field table, and the trim button, the
Edit Options sheet and the automatic format switch use the resolver. The app is not launched."""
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
ROW = (ROOT / 'src' / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8')
MAIN = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app, from its header to the closing brace at the same indent."""
    start = MAIN.index(signature)
    return MAIN[start:MAIN.index('\n    }\n', start)]


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class ResolverProgram(unittest.TestCase):
    # Scenario: build the pure resolver with its fixed cases and run them.
    def test_the_fixed_cases_pass(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder).resolve()
            program = folder / 'option-resolver-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'OptionResolver.swift'),
                 str(ROOT / 'tests' / 'option_resolver_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


class AppUsesTheResolver(unittest.TestCase):
    # Scenario: the old line "overrides[x] ?? options" (a file's full copy, else the batch) must never come back, because a full
    # copy stops later changes to Batch Defaults reaching the file (D-518).
    def test_no_copy_of_the_old_fallback_line(self):
        self.assertIsNone(re.search(r'overrides\[[^\]]*\]\s*\?\?\s*(workflow\.)?options', APP))

    # Scenario: the files are in the build, and the app reads a file's options in one place.
    def test_built_in_and_asked_in_one_place(self):
        for name in ('OptionResolver.swift', 'OptionDefaults.swift'):
            self.assertIn(f'"$apple_src/{name}"', BUILD)
        self.assertIn('func effectiveOptions(for source: URL) -> QueueOptions', MAIN)
        self.assertIn('OptionResolver.resolve(batch: options, override: overrides[source]', MAIN)

    # Scenario: every stored option of QueueOptions is in the field table; one left out would not be remembered for a file.
    def test_every_option_is_in_the_field_table(self):
        table = OPTIONS[OPTIONS.index('static let fields'):OPTIONS.index('/// The choice that applies')]
        names = set(re.findall(r'OptionField\("(\w+)"', table))
        stored = set(re.findall(r'^    var (\w+)\b(?!:? ?\w* ?\{ )(?:\s*[:=])', OPTIONS, re.M))
        # Computed properties are written as "var name: Type { ... }" and are not options.
        computed = set(re.findall(r'^    var (\w+): [\w<>\[\]?: ]+ \{', OPTIONS, re.M))
        self.assertEqual(stored - computed - names, set(), 'an option is missing from QueueOptions.fields')
        self.assertEqual(names - stored, set(), 'the field table names something that is not an option')

    # Scenario: the Trim button looks at the file's own format, not the batch format (deviation b).
    def test_trim_button_reads_the_files_own_format(self):
        self.assertNotIn('copiesWhole(workflow.options.format)', ROW)
        self.assertIn('copiesWhole(workflow.effectiveOptions(for: source).format)', ROW)

    # Scenario: an automatic format switch is kept apart and never writes a full copy (deviation e).
    def test_automatic_switches_are_not_full_overrides(self):
        choose = function('private func chooseUsableFormats(')
        self.assertIn('automaticFormats[url] = format', choose)
        self.assertIsNone(re.search(r'overrides\[url\]\s*=[^=]', choose))
        self.assertIn('switchFormatAutomatically(source, to: format)', MAIN)
        self.assertNotIn('overrides[source] = choice', MAIN)

    # Scenario: the sheet's Save records the earlier choices plus those changed in the sheet; the sheet starts from the effective options.
    def test_edit_options_records_changes_only(self):
        save = function('func saveOptions(')
        self.assertIn('OptionResolver.recorded(earlier: overrides[source]', save)
        self.assertIn('workflow.effectiveOptions(for: source)', ROW)
        self.assertIn('apply: { workflow.saveOptions($0, for: selection.source) }', MAIN)

    # Scenario: the "Custom" badge counts only the person's own changes, never an automatic format.
    def test_custom_badge_ignores_automatic_formats(self):
        self.assertIn('workflow.overrides[source] == nil ? "Batch Defaults" : "Custom"', ROW)
        self.assertNotIn('automaticFormats', ROW)


if __name__ == '__main__':
    unittest.main()
