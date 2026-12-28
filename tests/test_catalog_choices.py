# The Swift rules for the automatic lookup choices and the worker's messages (D-216, D-217).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""A window-less Swift program with a settings store in memory (nothing is written to a preference file)."""
# Path builds file paths that work from any folder the tests are started in.
from pathlib import Path
# shutil.which finds swiftc on PATH so the Swift test can be skipped when it is missing.
import shutil
# sys lets the file put the tests folder on the import path.
import sys
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# unittest is the test framework.
import unittest

# The tests folder is not a package, so add it to the import path before importing a sibling test module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The sibling module owns the helper that compiles and runs a small Swift check program.
import test_completion_action as harness


# Protects the Swift file CatalogChoices.swift (the automatic lookup choices: defaults, the payload sent to the
# worker, and the token rules). If its rules drift, lookups would use the wrong provider or token silently.
# The Swift check program does the real assertions; this class only compiles and runs it.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class CatalogChoicesTests(unittest.TestCase):
    # Scenario: compile CatalogChoices.swift and SettingsStore.swift with catalog_choices_check.swift and run it.
    # A failure means one of the Swift rules (defaults, payload, token handling) no longer holds, or the build broke.
    def test_defaults_payload_and_token_rules(self):
        # build_and_run compiles the listed Swift files plus the check program and fails the test on a non-zero exit.
        harness.build_and_run(self, ['CatalogChoices.swift', 'SettingsStore.swift'], 'catalog_choices_check.swift')


# Protects the build script: new Swift and Python files must be listed in BuildApp.command, or the built app
# would be missing them and every job would fail at run time.
class WiredIn(unittest.TestCase):
    # Scenario: read BuildApp.command as text and look for the new files.
    # A failure means the app build no longer compiles CatalogChoices.swift or no longer copies catalog_lookup.py.
    def test_the_new_files_are_in_the_build(self):
        # The build script sits one folder above tests/.
        build = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text()
        # The Swift source must be on the compile list.
        self.assertIn('"$apple_src/CatalogChoices.swift"', build)
        # The Python worker module must be copied into the app bundle.
        self.assertIn('catalog_lookup.py', build)       # a missing worker module once broke every job

    # Scenario: every `import name` line in remux_helper.py that names a local module must have that module
    # in the cp list of BuildApp.command. A failure means a worker module would be missing from the built app.
    def test_every_worker_module_imported_by_the_worker_is_copied(self):
        # The repository root, used to find both the build script and src/.
        root = Path(__file__).resolve().parents[1]
        # The whole build script as text.
        build = (root / 'BuildApp.command').read_text()
        # Take the brace list after `cp "$engine_src"/{`, cut at the closing brace, and split on commas into names.
        copied = set(build[build.index('cp "$engine_src"/{') :].split('}')[0].split(','))
        # re is imported here because only this test needs it.
        import re
        # Collect module names from `import name` lines (the pattern accepts catalog_lookup or any lowercase name).
        wanted = set(re.findall(r'^import (catalog_lookup|[a-z_]+)$', (root / 'src' / 'engine' / 'remux_helper.py').read_text(), re.M))
        # Keep only names that have a matching .py in src/ (standard-library imports have none).
        local = {name for name in wanted if (root / 'src' / 'engine' / f'{name}.py').exists()}
        # A module is missing when its file name does not appear in the copy list.
        missing = {name for name in local if f'{name}.py' not in ' '.join(copied)}
        # The set must be empty; any name left over is a module the app would lack.
        self.assertEqual(missing, set())


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
