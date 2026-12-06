# The Swift side of the grouped Properties view: its model rules and, later, the real view in windows never shown (#349).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""tests/properties_model_check.swift is built with src/PropertiesModel.swift and run on the stored golden models in
tests/fixtures/properties. No window is opened. HOME and TMPDIR must be scratch folders when this runs; tests/preference_guard.py
checks that nothing appeared in the real ~/Library/Preferences. Skipped without swiftc."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


def build(testcase, folder, name, sources, extra=()):
    program = Path(folder, name)
    built = subprocess.run(
        ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
         '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
         *[str(SRC / s) for s in sources], *map(str, extra), '-o', str(program)],
        capture_output=True, text=True, timeout=900)
    testcase.assertEqual(built.returncode, 0, built.stderr[-3000:])
    return program


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class ModelRules(unittest.TestCase):
    def test_the_rules_hold_on_every_stored_model(self):
        with tempfile.TemporaryDirectory() as folder:
            program = build(self, folder, 'properties-model-check', ['PropertiesModel.swift'],
                            [ROOT / 'tests' / 'properties_model_check.swift'])
            ran = preference_guard.run(self, [program, ROOT / 'tests' / 'fixtures' / 'properties'], timeout=180)
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('DECODED')))
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)


if __name__ == '__main__':
    unittest.main()
