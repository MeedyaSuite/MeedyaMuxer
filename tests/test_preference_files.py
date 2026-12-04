# No test program may write a preference file into the real home folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The source of every Swift check is read: none may open a settings domain of its own or write the standard one. The
programs that used to (the loss notice and sheet size checks) are also built and run by their own tests through
tests/preference_guard.py, which lists the real ~/Library/Preferences before and after."""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

TESTS = Path(__file__).resolve().parent
FORBIDDEN = (r'UserDefaults', r'suiteName', r'removePersistentDomain', r'CFPreferences', r'@AppStorage')


class NoPreferenceFiles(unittest.TestCase):
    def test_no_swift_check_touches_the_real_settings(self):
        checks = sorted(TESTS.glob('*.swift'))
        self.assertGreater(len(checks), 5)
        for path in checks:
            code = '\n'.join(line.split('//')[0] for line in path.read_text(encoding='utf-8').splitlines())
            for pattern in FORBIDDEN:
                self.assertNotRegex(code, pattern, f'{path.name} uses real settings; use MemorySettings')

    def test_no_python_test_writes_real_settings(self):
        for path in sorted(TESTS.glob('*.py')):
            text = path.read_text(encoding='utf-8')
            self.assertIsNone(re.search(r"\[[^\]]*'(?:/usr/bin/)?defaults',\s*'(?:write|delete)'", text), path.name)

    def test_the_guard_notices_a_file_of_this_run_and_nothing_else(self):
        before = {'a.plist'}
        after = {'a.plist', 'some-check-41.plist', 'other-77.plist', 'prog.plist', 'unrelated.plist'}
        self.assertEqual(preference_guard.made_by(before, after, '/tmp/x/prog', 41), ['prog.plist', 'some-check-41.plist'])


if __name__ == '__main__':
    unittest.main()
