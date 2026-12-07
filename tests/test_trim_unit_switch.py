# Issue #440, package P1: switching "Trim by" between Time and Frame never leaves a section in the wrong unit.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here, so no picker was clicked. What is checked: the rule
(src/TrimUnitSwitch.swift) is built with tests/trim_unit_check.swift and run with no window, and the source of
src/MacRemuxHelperApp.swift is read as text to prove both pickers and the restore of a stopped job use that one rule.
HOME and TMPDIR must be scratch folders when this runs. The program part needs swiftc."""
# Path builds file locations.
from pathlib import Path
# re searches the Swift source text.
import re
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
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# The build script, which must compile the rule file.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# The user guide.
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


# Runs the real rule code (no copy of it) with fixed cases.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RuleProgram(unittest.TestCase):
    """The pure rule, built and run."""

    # Scenario: every fixed case of the rule passes (same unit, ask when typed, restore in the right unit only).
    def test_the_rule_cases_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'trim-unit-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(Path(folder) / 'cache'), str(ROOT / 'src' / 'TrimUnitSwitch.swift'),
                 str(ROOT / 'tests' / 'trim_unit_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout)
            self.assertIn('PASSED', ran.stdout)


# Source pins: the wiring in the app.
class Wiring(unittest.TestCase):
    """Both pickers and the restore use the one rule."""

    # Scenario: the rule file is in the app build.
    def test_the_rule_file_is_compiled_into_the_app(self):
        self.assertIn('"$sources/TrimUnitSwitch.swift"', BUILD)

    # Scenario: the one shared setter exists and is the only place that writes the unit from a picker.
    def test_one_shared_setter_clears_both_tabs(self):
        body = APP.split('func changeTrimUnit(to unit: String)', 1)[1].split('/// Put a stopped single remux', 1)[0]
        self.assertIn('TrimUnitSwitch.decide', body)
        self.assertIn('remuxRanges = [:]', body)
        self.assertIn('joinRanges = [:]', body)
        self.assertIn('.askFirst', body)
        self.assertIn('objectWillChange.send()', body)  # Cancel redraws the picker with the old unit

    # Scenario: neither picker writes the unit or clears one tab by itself any more.
    def test_both_pickers_call_the_setter(self):
        self.assertEqual(APP.count('workflow.changeTrimUnit(to: $0)'), 2)
        self.assertNotRegex(APP, r'workflow\.joinUnit\s*=\s*\$0')
        self.assertNotIn('workflow.joinRanges = [:]; workflow.joinUnit', APP)

    # Scenario: a stopped job's section is restored only through the rule, and the unit it was typed in is kept.
    def test_restore_goes_through_the_rule_and_keeps_the_unit(self):
        restore = APP.split('private func restore(_ job: QueuedRemux)', 1)[1].split('private func clearStop', 1)[0]
        self.assertIn('TrimUnitSwitch.restore', restore)
        for line in restore.splitlines():  # the range is assigned only inside the rule's cases
            if 'remuxRanges[job.source] = job.trimRange' in line:
                self.assertIn('case .putBack', line)
        self.assertRegex(APP, r'trimRange: self\.trimRange\(source\), trimUnit: joinUnit')

    # Scenario: the user guide describes the confirmation.
    def test_the_guide_describes_the_question(self):
        self.assertIn('This clears the trim sections you typed', GUIDE)


# Runs the tests when this file is run directly.
if __name__ == '__main__':
    unittest.main()
