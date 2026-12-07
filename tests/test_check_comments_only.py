# Tests for tools/audit-checks/check_comments_only.py: comment-only edits pass, every other kind of edit fails.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small fixtures are written to temporary folders and compared as two directories, the same way the tool compares two refs."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'audit-checks' / 'check_comments_only.py'
spec = importlib.util.spec_from_file_location('check_comments_only', TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

PY = 'import os\n\n\ndef add(a, b):\n    """Add two numbers."""\n    total = a + b\n    s = """one\ntwo"""\n    return total, s\n'
SWIFT = 'import Foundation\n\nfunc add(_ a: Int, _ b: Int) -> Int {\n    let note = """\n    hello\n    """\n    return a + b + note.count\n}\n'
SHELL = '#!/bin/zsh\nset -eu\nname="world"\nprint -- "hello $name"\n'
C = '#include <stdio.h>\nint add(int a, int b) {\n    const char *s = "a // not a comment";\n    return a + b + (int)s[0];\n}\n'


class Base(unittest.TestCase):
    """Writes an old and a new copy of one file and runs the tool's per-file comparison."""

    def check(self, name, old, new):
        """Return the tool's reason (None when the change is comments only)."""
        return tool.compare(name, old, new)

    def run_dirs(self, name, old, new, new_mode=None):
        """Run the whole tool on two temporary directories and return its exit status."""
        with tempfile.TemporaryDirectory() as root:
            for side, text in (('old', old), ('new', new)):
                os.makedirs(os.path.join(root, side))
                path = os.path.join(root, side, name)
                with open(path, 'w', encoding='utf-8') as handle:
                    handle.write(text)
                os.chmod(path, 0o644)
            if new_mode:
                os.chmod(os.path.join(root, 'new', name), new_mode)
            return tool.main(['x', os.path.join(root, 'old'), os.path.join(root, 'new')])


class PythonCases(Base):
    """Python is compared through its syntax tree."""

    def test_comments_and_docstrings_pass(self):
        """Adding comments and rewriting a docstring changes nothing."""
        new = PY.replace('    total', '    # Add them.\n    total').replace('Add two numbers.', 'Adds the two numbers.')
        new = '# A header comment.\n' + new
        self.assertIsNone(self.check('a.py', PY, new))

    def test_trailing_comment_passes(self):
        """A comment at the end of a code line passes."""
        self.assertIsNone(self.check('a.py', PY, PY.replace('a + b\n', 'a + b  # sum\n')))

    def test_changed_constant_fails(self):
        """A changed number is caught."""
        self.assertIsNotNone(self.check('a.py', PY + 'x = 1\n', PY + 'x = 2\n'))

    def test_changed_operator_fails(self):
        """A changed operator is caught."""
        self.assertIsNotNone(self.check('a.py', PY, PY.replace('a + b', 'a - b')))

    def test_text_added_in_multiline_string_fails(self):
        """Text (even a comment) added inside a multi-line string changes the string."""
        self.assertIsNotNone(self.check('a.py', PY, PY.replace('one\ntwo', 'one\n# note\ntwo')))

    def test_removed_line_fails(self):
        """A removed statement is caught."""
        self.assertIsNotNone(self.check('a.py', PY, PY.replace('    total = a + b\n', '')))

    def test_changed_shebang_fails(self):
        """The shebang may not change."""
        old = '#!/usr/bin/env python3\nx = 1\n'
        self.assertIsNotNone(self.check('a.py', old, old.replace('python3', 'python')))

    def test_docstring_removal_leaves_pass(self):
        """A function holding only a docstring equals one holding only pass (same program)."""
        self.assertIsNone(self.check('a.py', 'def f():\n    """Doc."""\n', 'def f():\n    pass\n'))

    def test_directory_run_exit_codes(self):
        """The whole tool exits 0 for a comment edit and 1 for a code edit."""
        self.assertEqual(0, self.run_dirs('a.py', PY, '# note\n' + PY))
        self.assertEqual(1, self.run_dirs('a.py', PY, PY.replace('a + b', 'a * b')))

    def test_mode_change_fails(self):
        """A changed executable bit fails even when the text is the same."""
        self.assertEqual(1, self.run_dirs('a.py', PY, PY, 0o755))


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class SwiftCases(Base):
    """Swift is compared with comments stripped by a real scanner."""

    def test_comments_pass(self):
        """Line, doc and nested block comments pass."""
        new = SWIFT.replace('func add', '/// Adds.\n/* outer /* nested */ still */\nfunc add').replace('return', '// sum\n    return')
        self.assertIsNone(self.check('a.swift', SWIFT, new))

    def test_comment_marks_inside_strings_are_code(self):
        """`//` inside a string is not a comment, so changing it fails."""
        old = 'let u = "http://x"\n'
        self.assertIsNone(self.check('a.swift', old, '// c\n' + old))
        self.assertIsNotNone(self.check('a.swift', old, 'let u = "http://y"\n'))

    def test_text_in_multiline_string_fails(self):
        """Text added inside a multi-line string fails."""
        self.assertIsNotNone(self.check('a.swift', SWIFT, SWIFT.replace('hello', 'hello\n    // added')))

    def test_interpolation_and_raw_strings(self):
        """Comments inside an interpolation are comments; raw strings keep their text."""
        old = 'let a = "x\\(1 + 2)y"\nlet b = #"q"\\#(1)"#\n'
        self.assertIsNone(self.check('a.swift', old, old.replace('1 + 2', '1 /* c */ + 2')))
        self.assertIsNotNone(self.check('a.swift', old, old.replace('1 + 2', '1 + 3')))
        self.assertIsNotNone(self.check('a.swift', old, old.replace('#"q"', '#"r"')))

    def test_changed_operator_fails(self):
        """A changed operator fails."""
        self.assertIsNotNone(self.check('a.swift', SWIFT, SWIFT.replace('a + b', 'a - b')))

    def test_removed_line_fails(self):
        """A removed statement fails."""
        self.assertIsNotNone(self.check('a.swift', SWIFT, SWIFT.replace('import Foundation\n', '')))


@unittest.skipUnless(shutil.which('zsh'), 'zsh is needed')
class ShellCases(Base):
    """Shell files may only gain or lose whole-line comments."""

    def test_whole_line_comments_pass(self):
        """A comment line added above a command passes."""
        self.assertIsNone(self.check('a.zsh', SHELL, SHELL.replace('set -eu', '# Stop on errors.\nset -eu')))

    def test_changed_string_fails(self):
        """A changed string is code."""
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL.replace('hello', 'goodbye')))

    def test_changed_shebang_fails(self):
        """The shebang may not change."""
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL.replace('/bin/zsh', '/bin/bash')))

    def test_trailing_comment_fails(self):
        """A trailing comment changes a code line, so it fails (own-line comments only)."""
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL.replace('set -eu', 'set -eu  # x')))

    def test_hash_line_in_heredoc_is_content(self):
        """A `#` line inside a here-document is text the script prints."""
        old = '#!/bin/zsh\ncat <<EOF\nbody\nEOF\n'
        self.assertIsNotNone(self.check('a.zsh', old, old.replace('body', '# body')))

    def test_here_string_is_not_a_here_document(self):
        """`<<<` feeds a string; comment lines after it are still plain comments."""
        old = '#!/bin/zsh\ncat <<< "x"\nprint ok\n'
        self.assertIsNone(self.check('a.zsh', old, old.replace('print ok', '# note\nprint ok')))

    def test_syntax_error_fails(self):
        """A comment edit that breaks zsh -n fails."""
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL + '# fine\nif true; then\n'))


class CCases(Base):
    """C comments are stripped and strings are respected."""

    def test_comments_pass(self):
        """Block and line comments pass."""
        self.assertIsNone(self.check('a.c', C, C.replace('return', '/* sum */ return').replace('int add', '// add\nint add')))

    def test_string_with_slashes_is_code(self):
        """`//` inside a string is text."""
        self.assertIsNotNone(self.check('a.c', C, C.replace('a // not', 'b // not')))

    def test_changed_operator_fails(self):
        """A changed operator fails."""
        self.assertIsNotNone(self.check('a.c', C, C.replace('a + b', 'a - b')))


class GitCases(unittest.TestCase):
    """The tool compares two git refs and reports the exit status."""

    def test_same_ref_has_no_changes(self):
        """HEAD against HEAD passes with nothing changed."""
        run = subprocess.run(['/usr/bin/python3', str(TOOL), 'HEAD', 'HEAD'], capture_output=True, text=True,
                             cwd=str(TOOL.parents[2]))
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)
        self.assertIn('0 changed file(s) checked', run.stdout)


if __name__ == '__main__':
    unittest.main()
