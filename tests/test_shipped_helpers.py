# Checks that the helper programs are shipped in the app and used before any compiling (#712).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""BuildApp.command builds and signs hdr_measure, pgs_states, pgs_ocr (and pgs_images when it can be linked cleanly); the worker
finds them first and compiles only as the development fallback. Nothing here runs a full build."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

# The engine folder is added here so the file also runs alone.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))

import shipped_helpers  # noqa: E402
import singalong_step  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
WORKER = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')


# Run a function with MEEDYA_HELPER_DIR set to a folder, then put the environment back.
def with_folder(folder, action):
    old = os.environ.get(shipped_helpers.HELPER_DIR_ENV)
    os.environ[shipped_helpers.HELPER_DIR_ENV] = str(folder)
    try:
        return action()
    finally:
        if old is None:
            del os.environ[shipped_helpers.HELPER_DIR_ENV]
        else:
            os.environ[shipped_helpers.HELPER_DIR_ENV] = old


class ShippedHelpers(unittest.TestCase):
    # Scenario: a helper in the named folder is found; one that is missing or not executable is not.
    def test_found_only_when_executable(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(with_folder(folder, lambda: shipped_helpers.shipped('hdr_measure')))
            program = Path(folder) / 'hdr_measure'
            program.write_text('#!/bin/sh\n')
            self.assertIsNone(with_folder(folder, lambda: shipped_helpers.shipped('hdr_measure')), 'not executable')
            program.chmod(0o755)
            self.assertEqual(with_folder(folder, lambda: shipped_helpers.shipped('hdr_measure')), program)

    # Scenario: the singalong step uses the shipped helper without compiling, and compiles when there is none.
    def test_ensure_program_prefers_shipped_and_falls_back(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as scratch:
            program = Path(folder) / 'pgs_states'
            program.write_text('#!/bin/sh\n')
            program.chmod(0o755)
            compiled = []
            build = lambda target: (compiled.append(target), Path(target).write_text('x'))
            got = with_folder(folder, lambda: singalong_step.ensure_program(scratch, 'pgs-states', build, 'pgs_states'))
            self.assertEqual(got, program)
            self.assertEqual(compiled, [], 'the shipped helper means no compiling')
            with tempfile.TemporaryDirectory() as empty:
                got = with_folder(empty, lambda: singalong_step.ensure_program(scratch, 'pgs-states', build, 'pgs_states'))
            self.assertEqual(got, Path(scratch) / 'pgs-states')
            self.assertEqual(len(compiled), 1, 'no shipped helper: the development fallback compiles')

    # Scenario: the worker asks for the shipped helper before every compile step.
    def test_worker_looks_first(self):
        for name in ('hdr_measure', 'pgs_images', 'pgs_ocr'):
            self.assertIn(f"shipped_helpers.shipped('{name}')", WORKER, name)
        self.assertIn("'pgs_states')", (ROOT / 'src' / 'engine' / 'singalong_step.py').read_text(encoding='utf-8'))
        self.assertIn('hdr_measure.compile_helper(source', WORKER, 'the fallback is kept')
        self.assertIn('The brightness measuring program is missing', WORKER, 'the plain refusal is kept')

    # Scenario: BuildApp compiles and signs every helper, and copies the lookup module.
    def test_build_lists_the_compile_and_sign_steps(self):
        for source in ('hdr_measure.c', 'pgs_states.c', 'pgs_images.c', 'pgs_ocr.swift'):
            self.assertIn(source, BUILD, source)
        for name in ('hdr_measure', 'pgs_states', 'pgs_ocr', 'pgs_images'):
            self.assertIn(f'Contents/MacOS/{name}"', BUILD, name)
        self.assertIn('for shipped_helper in hdr_measure pgs_states pgs_ocr pgs_images', BUILD)
        self.assertIn('"${sign[@]}" --force "$bundle/Contents/MacOS/$shipped_helper"', BUILD)
        self.assertIn('shipped_helpers.py', BUILD)
        self.assertIn('MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH', BUILD)

    # Scenario: the disc image check asks for the helpers the app has.
    def test_dmg_check(self):
        dmg = (ROOT / 'tools' / 'make_dmg.zsh').read_text(encoding='utf-8')
        self.assertIn('for shipped_helper in hdr_measure pgs_states pgs_ocr pgs_images', dmg)


if __name__ == '__main__':
    unittest.main()
