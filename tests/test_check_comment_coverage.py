# Tests for tools/audit-checks/check_comment_coverage.py: headers, declaration comments and line comments are counted.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small fixtures are written to a temporary folder and measured with the tool's own `measure` function."""
# importlib.util loads the tool by file path, because tools/audit-checks is not an importable package.
import importlib.util
# os.path.join builds the fixture file path.
import os
# Path locates the tool relative to this test file.
from pathlib import Path
# tempfile makes throwaway folders for the fixture files.
import tempfile
# unittest is the standard test framework.
import unittest

# Absolute path of the tool under test: parents[1] is the project root, then tools/audit-checks.
TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'audit-checks' / 'check_comment_coverage.py'
# Build a module spec from the file path (the tool has a hyphenated folder, so a normal import cannot find it).
spec = importlib.util.spec_from_file_location('check_comment_coverage', TOOL)
# Create an empty module object from that spec.
tool = importlib.util.module_from_spec(spec)
# Run the tool's code so its functions (measure, main) exist on the module.
spec.loader.exec_module(tool)

# A minimal valid Python header: a purpose line plus the exact copyright line the tool looks for.
HEADER_PY = '# What this file is for: it adds numbers together.\n# Copyright © 2026 MWBM Partners. All rights reserved.\n'
# The same for Swift, using // comments; note the year range with an en dash is accepted.
HEADER_SWIFT = '// What this file is for: it adds numbers together.\n// Copyright © 2026–2027 MWBM Partners. All rights reserved.\n'


# Test helper: measures a fixture without each test repeating the file handling.
def measure(name, text, language):
    """Write text to a temporary file called name and return the tool's counts for it."""
    # A temporary folder is removed when the with-block ends.
    with tempfile.TemporaryDirectory() as root:
        # The file name decides nothing; the language argument chooses the parser, but a real extension keeps the fixture realistic.
        path = os.path.join(root, name)
        # Open for writing as UTF-8 because the copyright sign is not ASCII.
        with open(path, 'w', encoding='utf-8') as handle:
            # Write the fixture text.
            handle.write(text)
        # Measure after the file is closed so all bytes are on disk; return the tool's dictionary of counts.
        return tool.measure(path, language)


# Protects the coverage tool's counting rules, which the comment sweep (B1) relies on to prove files are documented.
# If these counts drifted, the project's coverage numbers would silently mislead. Each test builds a tiny file whose
# correct counts are known by hand, so a wrong parser shows up as a wrong number.
class CoverageCases(unittest.TestCase):
    """Each language is measured on a tiny file with known answers."""

    # Scenario: four header variants. Failure means the tool accepts or rejects file headers wrongly.
    def test_python_header_needed(self):
        """A file with the copyright and a purpose line has a header; one without does not."""
        # Purpose line plus the exact copyright line: counts as a header.
        self.assertTrue(measure('a.py', HEADER_PY + 'x = 1\n', 'python')['header'])
        # No comment at all: no header.
        self.assertFalse(measure('a.py', 'x = 1\n', 'python')['header'])
        # Copyright line but no purpose line: not a header.
        self.assertFalse(measure('a.py', '# Copyright © 2026 MWBM Partners. All rights reserved.\nx = 1\n', 'python')['header'])
        # Purpose line but a copyright line in the wrong form: not a header.
        self.assertFalse(measure('a.py', '# Adds numbers for the whole app today.\n# Copyright 2026 somebody.\nx = 1\n', 'python')['header'])

    # Scenario: three functions, one documented by a docstring, one by a comment above, one undocumented.
    # Failure means declaration or line coverage is miscounted.
    def test_python_docs_and_lines(self):
        """A docstring or comment above covers a function; a comment above or beside covers a line."""
        # Fixture source text: one() has a docstring, a comment-covered line, a bare line and a trailing-comment line;
        # two() has a comment above it; three() has nothing. Adjacent string literals are joined by Python.
        text = (HEADER_PY + 'def one():\n    """Doc."""\n    # Set x.\n    x = 1\n    y = 2\n    z = 3  # three\n\n'
                '# Second.\ndef two():\n    return 1\n\n\ndef three():\n    return 2\n')
        # Measure the fixture as Python.
        counts = measure('a.py', text, 'python')
        # Three declarations (one, two, three), of which two are documented.
        self.assertEqual((3, 2), (counts['decls'], counts['docs']))
        # Five code lines count as 'doing' lines: x, y, z and the two return statements.
        self.assertEqual(5, counts['doing'])
        # Only two are covered: x (comment above) and z (trailing comment); the returns have none.
        self.assertEqual(2, counts['covered'])

    # Scenario: a list literal spread over four lines. Failure means continuation lines are wrongly counted as separate work.
    def test_python_continuation_and_closers_not_counted(self):
        """Lines inside brackets and a lone closer are not separate doing lines."""
        # Only the first line 'values = [' starts a statement; the inner numbers and the closing bracket continue it.
        counts = measure('a.py', HEADER_PY + 'values = [\n    1,\n    2,\n]\n', 'python')
        # So exactly one doing line is expected.
        self.assertEqual(1, counts['doing'])

    # Scenario: invalid Python. Failure means a broken file would be reported as measured instead of unreadable.
    def test_python_syntax_error_unreadable(self):
        """A file that does not parse is reported as unreadable."""
        # measure returns None for source that does not parse; assertIsNone checks that.
        self.assertIsNone(measure('a.py', 'def (:\n', 'python'))

    # Scenario: Swift declarations with // versus ///. Failure means plain comments wrongly count as documentation (or /// is missed).
    def test_swift_doc_comment_needed(self):
        """Only `///` documents a Swift declaration; `//` does not."""
        # Fixture: func add has a /// doc comment and one // line comment; struct S has only a plain // comment above it.
        text = (HEADER_SWIFT + '/// Adds.\nfunc add() {\n    // Sum.\n    let a = 1\n    let b = 2\n}\n\n'
                '// Not a doc comment.\nstruct S {\n    var x = 1\n}\n')
        # Measure as Swift.
        counts = measure('a.swift', text, 'swift')
        # The header (purpose line plus copyright) must be recognised in // style.
        self.assertTrue(counts['header'])
        # Two declarations, one documented: only /// counts as documentation.
        self.assertEqual((2, 1), (counts['decls'], counts['docs']))
        # Three code lines (let a, let b, var x); only 'let a' has a comment directly above it.
        self.assertEqual((3, 1), (counts['doing'], counts['covered']))

    # Scenario: a Swift triple-quoted string spanning lines. Failure means string text is miscounted as code.
    def test_swift_multiline_string_lines_not_counted(self):
        """Lines inside a triple-quoted string are text, not doing lines."""
        # The lines 'hello' and 'world' are string contents; only the 'let t = ...' statement is code.
        counts = measure('a.swift', HEADER_SWIFT + 'let t = """\nhello\nworld\n"""\n', 'swift')
        # So exactly one doing line is expected.
        self.assertEqual(1, counts['doing'])

    # Scenario: two zsh functions, one with a comment block and one without, plus a here-document.
    # Failure means shell functions, trailing comments or here-document text are mishandled.
    def test_shell_function_and_lines(self):
        """A shell function needs a comment block; heredoc lines are not counted."""
        # Fixture: a shebang, header, then greet() (documented, one trailing-comment line), other() (undocumented) and a here-document.
        text = ('#!/bin/zsh\n# What this file is for: it greets the user.\n# Copyright © 2026 MWBM Partners. All rights reserved.\n'
                '# Greets.\ngreet() {\n  print hi  # say hi\n}\nother() {\n  print no\n}\ncat <<EOF\ntext\nEOF\n')
        # Measure as shell; the .zsh name matches how the project names such scripts.
        counts = measure('a.zsh', text, 'shell')
        # The header must be recognised after the shebang line.
        self.assertTrue(counts['header'])
        # Two functions, one documented.
        self.assertEqual((2, 1), (counts['decls'], counts['docs']))
        # Three doing lines (print hi, print no, cat); only 'print hi' is covered, by its trailing comment; the heredoc body line 'text' is excluded.
        self.assertEqual((3, 1), (counts['doing'], counts['covered']))

    # Scenario: a C function whose body has a string containing //. Failure means // inside a string is wrongly taken as a comment.
    def test_c_function(self):
        """A C function is a declaration; strings with slashes do not open comments."""
        # Fixture: /* */ header, a documented function add(), a string "//" and a trailing /* sum */ comment.
        text = ('/* What this file is for: it adds numbers.\n * Copyright © 2026 MWBM Partners. All rights reserved.\n */\n'
                '/* Adds. */\nint add(int a, int b) {\n    const char *s = "//";\n    return a + b; /* sum */\n}\n')
        # Measure as C.
        counts = measure('a.c', text, 'c')
        # The /* */ header must be recognised.
        self.assertTrue(counts['header'])
        # One declaration, documented.
        self.assertEqual((1, 1), (counts['decls'], counts['docs']))
        # Two code lines; only the return has a (trailing) comment, so the string line is not wrongly counted as covered.
        self.assertEqual((2, 1), (counts['doing'], counts['covered']))

    # Scenario: the command-line entry point with and without --fail-under. Failure means the exit status no longer signals low coverage to scripts and CI.
    def test_fail_under_exit_status(self):
        """With a minimum the tool exits 1 when a file is below it, and 0 without one."""
        # A temporary folder for the fixture.
        with tempfile.TemporaryDirectory() as root:
            # Path of a tiny Python file.
            path = os.path.join(root, 'a.py')
            # Open it for writing as UTF-8.
            with open(path, 'w', encoding='utf-8') as handle:
                # Header plus one undocumented statement, so coverage is below 50 percent.
                handle.write(HEADER_PY + 'x = 1\n')
            # Without --fail-under the tool only reports, so it exits 0.
            self.assertEqual(0, tool.main(['x', '--paths', path]))
            # With --fail-under 50 the file is below the minimum, so it exits 1.
            self.assertEqual(1, tool.main(['x', '--paths', path, '--fail-under', '50']))


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
