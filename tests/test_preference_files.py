# No test program may write a preference file into the real home folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The source of every Swift check is read: none may open a settings domain of its own or write the standard one. The
programs that used to (the loss notice and sheet size checks) are also built and run by their own tests through
tests/preference_guard.py, which lists the real ~/Library/Preferences before and after."""
# pathlib.Path gives file-system paths with glob and read_text helpers.
from pathlib import Path
# re is used to search the Python test sources for a forbidden defaults command.
import re
# sys.path is extended below so the sibling helper module can be imported.
import sys
# unittest is the standard test framework this repository uses.
import unittest

# Put the tests folder first on the import path so "import preference_guard" finds tests/preference_guard.py.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard holds made_by(), the function whose filtering rule is tested at the bottom of this file.
import preference_guard

# The folder this test file lives in (tests/); every Swift check and Python test is searched from here.
TESTS = Path(__file__).resolve().parent
# Names that, in Swift, reach the real macOS settings store; any of them in a check could write a preference file.
FORBIDDEN = (r'UserDefaults', r'suiteName', r'removePersistentDomain', r'CFPreferences', r'@AppStorage')


# Protects the owner's real ~/Library/Preferences: test programs run on a developer machine and a stray settings write
# would change the real app's behaviour or leave files behind. These tests read sources as text (no program is run
# here) and test the helper that spots files created during a run.
class NoPreferenceFiles(unittest.TestCase):
    # Scenario: every tests/*.swift check is scanned for real-settings API names (comments ignored). A failure means a
    # Swift check could write real preferences and must use MemorySettings instead.
    def test_no_swift_check_touches_the_real_settings(self):
        # All Swift check programs in the tests folder, in a stable order so failures are reproducible.
        checks = sorted(TESTS.glob('*.swift'))
        # Guard against a wrong folder or glob: finding five or fewer would make the loop below pass without testing anything.
        self.assertGreater(len(checks), 5)
        # Examine each Swift check in turn.
        for path in checks:
            # Join the file's lines after cutting each at '//' so a name mentioned only in a comment does not count.
            code = '\n'.join(line.split('//')[0] for line in path.read_text(encoding='utf-8').splitlines())
            # Test every forbidden name against this file.
            for pattern in FORBIDDEN:
                # The failure message names the file and the safe replacement.
                self.assertNotRegex(code, pattern, f'{path.name} uses real settings; use MemorySettings')

    # Scenario: every Python test is scanned for a "defaults write" or "defaults delete" command line. A failure means
    # a test would run the macOS defaults tool against the real settings.
    def test_no_python_test_writes_real_settings(self):
        # Every Python test module, sorted for a stable order.
        for path in sorted(TESTS.glob('*.py')):
            # Read the whole module as text; nothing is imported or run.
            text = path.read_text(encoding='utf-8')
            # Looks for a list literal holding 'defaults' (optionally with /usr/bin/) followed by 'write' or 'delete'.
            self.assertIsNone(re.search(r"\[[^\]]*'(?:/usr/bin/)?defaults',\s*'(?:write|delete)'", text), path.name)

    # Scenario: a before/after listing of the preferences folder where several new files appear. A failure means the
    # guard would blame innocent files (or miss its own run's files) when it reports leaks.
    def test_the_guard_notices_a_file_of_this_run_and_nothing_else(self):
        # The folder listing taken before the program ran.
        before = {'a.plist'}
        # The listing after: one old file, two files named with the program's process id 41 or the program's name, and an
        # unrelated newcomer. Only some of the newcomers belong to this run.
        after = {'a.plist', 'some-check-41.plist', 'other-77.plist', 'prog.plist', 'unrelated.plist'}
        # Only files whose name carries the program's name or process id 41 are reported, sorted; other-77 and unrelated are not.
        self.assertEqual(preference_guard.made_by(before, after, '/tmp/x/prog', 41), ['prog.plist', 'some-check-41.plist'])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
