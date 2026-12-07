# The Swift rules for the automatic lookup choices and the worker's messages (D-216, D-217).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A window-less Swift program with a settings store in memory (nothing is written to a preference file)."""
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_completion_action as harness


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class CatalogChoicesTests(unittest.TestCase):
    def test_defaults_payload_and_token_rules(self):
        harness.build_and_run(self, ['CatalogChoices.swift', 'SettingsStore.swift'], 'catalog_choices_check.swift')


class WiredIn(unittest.TestCase):
    def test_the_new_files_are_in_the_build(self):
        build = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text()
        self.assertIn('"$sources/CatalogChoices.swift"', build)
        self.assertIn('catalog_lookup.py', build)       # a missing worker module once broke every job

    def test_every_worker_module_imported_by_the_worker_is_copied(self):
        root = Path(__file__).resolve().parents[1]
        build = (root / 'BuildApp.command').read_text()
        copied = set(build[build.index('cp "$sources"/{') :].split('}')[0].split(','))
        import re
        wanted = set(re.findall(r'^import (catalog_lookup|[a-z_]+)$', (root / 'src' / 'remux_helper.py').read_text(), re.M))
        local = {name for name in wanted if (root / 'src' / f'{name}.py').exists()}
        missing = {name for name in local if f'{name}.py' not in ' '.join(copied)}
        self.assertEqual(missing, set())


if __name__ == '__main__':
    unittest.main()
