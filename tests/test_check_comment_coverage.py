# Tests for tools/audit-checks/check_comment_coverage.py: headers, declaration comments and line comments are counted.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small fixtures are written to a temporary folder and measured with the tool's own `measure` function."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'audit-checks' / 'check_comment_coverage.py'
spec = importlib.util.spec_from_file_location('check_comment_coverage', TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

HEADER_PY = '# What this file is for: it adds numbers together.\n# Copyright © 2026 MWBM Partners. All rights reserved.\n'
HEADER_SWIFT = '// What this file is for: it adds numbers together.\n// Copyright © 2026–2027 MWBM Partners. All rights reserved.\n'


def measure(name, text, language):
    """Write text to a temporary file called name and return the tool's counts for it."""
    with tempfile.TemporaryDirectory() as root:
        path = os.path.join(root, name)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return tool.measure(path, language)


class CoverageCases(unittest.TestCase):
    """Each language is measured on a tiny file with known answers."""

    def test_python_header_needed(self):
        """A file with the copyright and a purpose line has a header; one without does not."""
        self.assertTrue(measure('a.py', HEADER_PY + 'x = 1\n', 'python')['header'])
        self.assertFalse(measure('a.py', 'x = 1\n', 'python')['header'])
        self.assertFalse(measure('a.py', '# Copyright © 2026 MWBM Partners. All rights reserved.\nx = 1\n', 'python')['header'])
        self.assertFalse(measure('a.py', '# Adds numbers for the whole app today.\n# Copyright 2026 somebody.\nx = 1\n', 'python')['header'])

    def test_python_docs_and_lines(self):
        """A docstring or comment above covers a function; a comment above or beside covers a line."""
        text = (HEADER_PY + 'def one():\n    """Doc."""\n    # Set x.\n    x = 1\n    y = 2\n    z = 3  # three\n\n'
                '# Second.\ndef two():\n    return 1\n\n\ndef three():\n    return 2\n')
        counts = measure('a.py', text, 'python')
        self.assertEqual((3, 2), (counts['decls'], counts['docs']))
        self.assertEqual(5, counts['doing'])
        self.assertEqual(2, counts['covered'])

    def test_python_continuation_and_closers_not_counted(self):
        """Lines inside brackets and a lone closer are not separate doing lines."""
        counts = measure('a.py', HEADER_PY + 'values = [\n    1,\n    2,\n]\n', 'python')
        self.assertEqual(1, counts['doing'])

    def test_python_syntax_error_unreadable(self):
        """A file that does not parse is reported as unreadable."""
        self.assertIsNone(measure('a.py', 'def (:\n', 'python'))

    def test_swift_doc_comment_needed(self):
        """Only `///` documents a Swift declaration; `//` does not."""
        text = (HEADER_SWIFT + '/// Adds.\nfunc add() {\n    // Sum.\n    let a = 1\n    let b = 2\n}\n\n'
                '// Not a doc comment.\nstruct S {\n    var x = 1\n}\n')
        counts = measure('a.swift', text, 'swift')
        self.assertTrue(counts['header'])
        self.assertEqual((2, 1), (counts['decls'], counts['docs']))
        self.assertEqual((3, 1), (counts['doing'], counts['covered']))

    def test_swift_multiline_string_lines_not_counted(self):
        """Lines inside a triple-quoted string are text, not doing lines."""
        counts = measure('a.swift', HEADER_SWIFT + 'let t = """\nhello\nworld\n"""\n', 'swift')
        self.assertEqual(1, counts['doing'])

    def test_shell_function_and_lines(self):
        """A shell function needs a comment block; heredoc lines are not counted."""
        text = ('#!/bin/zsh\n# What this file is for: it greets the user.\n# Copyright © 2026 MWBM Partners. All rights reserved.\n'
                '# Greets.\ngreet() {\n  print hi  # say hi\n}\nother() {\n  print no\n}\ncat <<EOF\ntext\nEOF\n')
        counts = measure('a.zsh', text, 'shell')
        self.assertTrue(counts['header'])
        self.assertEqual((2, 1), (counts['decls'], counts['docs']))
        self.assertEqual((3, 1), (counts['doing'], counts['covered']))

    def test_c_function(self):
        """A C function is a declaration; strings with slashes do not open comments."""
        text = ('/* What this file is for: it adds numbers.\n * Copyright © 2026 MWBM Partners. All rights reserved.\n */\n'
                '/* Adds. */\nint add(int a, int b) {\n    const char *s = "//";\n    return a + b; /* sum */\n}\n')
        counts = measure('a.c', text, 'c')
        self.assertTrue(counts['header'])
        self.assertEqual((1, 1), (counts['decls'], counts['docs']))
        self.assertEqual((2, 1), (counts['doing'], counts['covered']))

    def test_fail_under_exit_status(self):
        """With a minimum the tool exits 1 when a file is below it, and 0 without one."""
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, 'a.py')
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(HEADER_PY + 'x = 1\n')
            self.assertEqual(0, tool.main(['x', '--paths', path]))
            self.assertEqual(1, tool.main(['x', '--paths', path, '--fail-under', '50']))


if __name__ == '__main__':
    unittest.main()
