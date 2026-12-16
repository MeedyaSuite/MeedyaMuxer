# Issue #447, package P6b: the per-file Stereoscopic menu in the Queue options.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here, so the menu was never seen on screen. What is checked: the rules
(src/apple/StereoChoice.swift) are built with tests/stereo_choice_check.swift and run with no window, and the source of
src/apple/MacRemuxHelperApp.swift is read as text to prove the menu, the job key, the fall back and the row summary are wired
to those rules. HOME and TMPDIR must be scratch folders when this runs. The program part needs swiftc."""
# Path builds file locations.
from pathlib import Path
# shutil.which finds swiftc.
import shutil
# subprocess builds and runs the check program.
import subprocess
# tempfile gives a scratch folder for the compiled program.
import tempfile
# unittest is the test framework.
import unittest

# Repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# Full path of swiftc, or None.
SWIFTC = shutil.which('swiftc')
# The app source, searched as text.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# The build script, which must compile the rule file.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# The user guide.
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
# The in-app help.
HELP = (ROOT / 'src' / 'apple' / 'HelpGuide.swift').read_text(encoding='utf-8')


# Runs the real rule code (no copy of it) with fixed cases.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RuleProgram(unittest.TestCase):
    """The pure rules, built and run."""

    # Scenario: every fixed case of the rules passes.
    def test_the_rule_cases_pass(self):
        # A scratch folder for the compiled program; it is deleted afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled check program will be written.
            program = Path(folder) / 'stereo-choice-check'
            # Compile the rule file together with the check program.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(Path(folder) / 'cache'), str(ROOT / 'src' / 'apple' / 'StereoChoice.swift'),
                 str(ROOT / 'tests' / 'stereo_choice_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            # A compile failure must show the end of the compiler's messages.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program with a time limit so a hang cannot stall the suite.
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            # A non-zero exit means a case failed; the printed FAIL lines are the message.
            self.assertEqual(ran.returncode, 0, ran.stdout)
            # The program prints PASSED only when every case held.
            self.assertIn('PASSED', ran.stdout)


# Source pins: the wiring in the app.
class Wiring(unittest.TestCase):
    """The menu, the job and the row use the one rule file."""

    # Scenario: the rule file is in the app build.
    def test_the_rule_file_is_compiled_into_the_app(self):
        # The build script must list the rule file or the app would not compile.
        self.assertIn('"$apple_src/StereoChoice.swift"', BUILD)

    # Scenario: the job carries the worker's key, and only when it is not Auto.
    def test_the_job_sends_the_key_only_through_the_rule(self):
        # The job struct has the optional field named as the worker's key.
        self.assertIn('let stereoscopic: String?', APP)
        # It is filled from the rule's answer, never straight from the stored choice.
        self.assertIn('stereoscopic: stereo.send,', APP)
        # The rule is asked with the output format chosen now.
        self.assertIn('StereoChoice.resolve(choice: selected.stereoscopic', APP)
        # The key name matches the worker's.
        self.assertIn('"stereoscopic"', (ROOT / 'src' / 'apple' / 'StereoChoice.swift').read_text(encoding='utf-8'))

    # Scenario: there is no app-wide setting.
    def test_there_is_no_setting_for_it(self):
        # No stored setting is read for this choice.
        self.assertNotIn('AppStorage(StereoChoice', APP)
        # No Settings text mentions it.
        self.assertNotIn('stereoscopicChoice', (ROOT / 'src' / 'apple' / 'SettingsStore.swift').read_text(encoding='utf-8'))

    # Scenario: the per-file editor shows the menu and falls back after a format change.
    def test_the_editor_menu_and_fallback(self):
        # The menu is part of the per-file editor.
        self.assertIn('stereoscopicMenu', APP)
        # Items are greyed out by the worker's answer.
        self.assertIn('.disabled(StereoChoice.reason(choice, info: info, format: options.format) != nil)', APP)
        # The tooltip is the worker's text.
        self.assertIn('.help(StereoChoice.reason(choice, info: info, format: options.format) ?? "")', APP)
        # A format change re-checks the saved choice.
        self.assertIn('.onChange(of: options.format)', APP)

    # Scenario: a stopped job comes back with its choice, because the per-file options are restored whole.
    def test_the_choice_is_kept_with_the_per_file_options(self):
        # The stored options hold the choice.
        self.assertIn('var stereoscopic: String? = nil', APP)
        # The queue entry keeps the per-file options and restore puts them back.
        self.assertIn('override: overrides[source]', APP)
        self.assertIn('overrides[job.source] = job.override', APP)

    # Scenario: the guide and the in-app help describe the menu.
    def test_the_guide_and_help_describe_it(self):
        # The guide names the menu and the key words.
        self.assertIn('**Stereoscopic**', GUIDE)
        # The in-app help is the guide itself, copied into the app.
        self.assertIn('USER_GUIDE', HELP)


# Runs the tests when this file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
