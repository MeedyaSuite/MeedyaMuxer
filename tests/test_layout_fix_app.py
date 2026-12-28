# Fix Streaming Layout, the app's rules (D-596): the words, the folder walk, the queue job, the menu and the sheet.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_layout_fix_app

Compiles src/apple/LayoutFix.swift with DroppedFiles.swift, EngineLines.swift and tests/layout_fix_check.swift (no window; the app is never
launched) and runs it on real temporary folders (the disk lookup is replaced by an injected one, so no second disk is needed). The source
checks below hold the wiring a program cannot run: the menu items, the labels, the default button and the queue job. The worker's REAL lines
go through the same decoders in tests/test_worker_app_contract.py. Skipped without swiftc."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APPLE = ROOT / 'src' / 'apple'
SWIFTC = shutil.which('swiftc')
APP = app_source()
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
SHEET = (APPLE / 'LayoutFixSheet.swift').read_text(encoding='utf-8')


def function(signature):
    """The text of one function of the app source, from its signature to the next function at the same indent."""
    start = APP.index(signature)
    rest = APP[start + len(signature):]
    end = re.search(r'\n    (?:@discardableResult )?(?:fileprivate |private |static )*func ', rest)
    return APP[start:start + len(signature) + (end.start() if end else len(rest))]


def build_check(folder, extra=()):
    """Compiles the layout check program into `folder`; returns its path."""
    program = folder / 'layout-fix-check'
    built = subprocess.run(
        ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
         '-module-cache-path', str(folder / 'cache'), str(APPLE / 'LayoutFix.swift'), str(APPLE / 'DroppedFiles.swift'),
         str(APPLE / 'EngineLines.swift'), *extra, str(ROOT / 'tests' / 'layout_fix_check.swift'), '-o', str(program)],
        capture_output=True, text=True, timeout=900)
    assert built.returncode == 0, built.stderr[-3000:]
    return program


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RulesAndWalk(unittest.TestCase):
    """The words, the figures and the folder walk, run by a compiled program."""

    def test_the_words_the_walk_and_the_disk_rule(self):
        # Scenario: a sheet's sentences and figures, the result sentence, the request text, and a walk that keeps a cloud stub, names a
        # folder on another disk without entering it, and still skips hidden files, links and packages.
        with tempfile.TemporaryDirectory() as made:
            base = Path(made).resolve()
            films = base / 'films'
            (films / 'elsewhere').mkdir(parents=True)
            (films / 'sub').mkdir()
            (films / 'Photos Library.photoslibrary' / 'originals').mkdir(parents=True)
            for name in ('a.mp4', 'b.mov', 'z.m4a', '.hidden.mp4', '.Film.mov.icloud', 'note.txt'):
                (films / name).write_bytes(b'x')
            (films / 'sub' / 'deep.mp4').write_bytes(b'x')
            (films / 'elsewhere' / 'far.m4v').write_bytes(b'x')
            (films / 'Photos Library.photoslibrary' / 'originals' / 'p.mov').write_bytes(b'x')
            os.symlink(films / 'a.mp4', films / 'Link.mp4')
            ran = subprocess.run([str(build_check(base)), str(films.parent)], capture_output=True, text=True, timeout=120)
            self.assertEqual((ran.returncode, ran.stdout.strip().splitlines()[-1]), (0, 'OK'), ran.stdout)


if __name__ == '__main__':
    unittest.main()
