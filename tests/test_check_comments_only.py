# Tests for tools/audit-checks/check_comments_only.py: comment-only edits pass, every other kind of edit fails.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small fixtures are written to temporary folders and compared as two directories, the same way the tool compares two refs."""
# importlib.util loads the tool from its file path (its folder name has a hyphen, so it cannot be imported normally).
import importlib.util
# os makes folders and sets file permissions in the fixtures.
import os
# Path locates the tool relative to this test file.
from pathlib import Path
# shutil.which finds out whether swiftc and zsh exist so those test classes can be skipped.
import shutil
# subprocess runs the tool as a separate process in the git test.
import subprocess
# tempfile makes throwaway folders for old and new fixture copies.
import tempfile
# unittest is the standard test framework.
import unittest

# Path of the tool under test (project root, then tools/audit-checks).
TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'audit-checks' / 'check_comments_only.py'
# Build a module spec from that path.
spec = importlib.util.spec_from_file_location('check_comments_only', TOOL)
# Create an empty module from the spec.
tool = importlib.util.module_from_spec(spec)
# Execute the tool's code so tool.compare and tool.main exist.
spec.loader.exec_module(tool)

# Python fixture with a docstring, an ordinary statement and a multi-line string (text inside it must never change).
PY = 'import os\n\n\ndef add(a, b):\n    """Add two numbers."""\n    total = a + b\n    s = """one\ntwo"""\n    return total, s\n'
# Swift fixture containing a multi-line string literal, where comment-like text would be real text.
SWIFT = 'import Foundation\n\nfunc add(_ a: Int, _ b: Int) -> Int {\n    let note = """\n    hello\n    """\n    return a + b + note.count\n}\n'
# Shell fixture: shebang, a setting, a variable and a command; only whole-line comments may be added to shell.
SHELL = '#!/bin/zsh\nset -eu\nname="world"\nprint -- "hello $name"\n'
# C fixture whose string contains // so that it is not mistaken for a comment.
C = '#include <stdio.h>\nint add(int a, int b) {\n    const char *s = "a // not a comment";\n    return a + b + (int)s[0];\n}\n'


# Shared base for every case class: gives them the two helpers below.
# It exists so each language's tests can ask 'is this edit comments only?' in one line.
class Base(unittest.TestCase):
    """Writes an old and a new copy of one file and runs the tool's per-file comparison."""

    # Compare one old/new text pair for a file name; the extension picks the language rules.
    def check(self, name, old, new):
        """Return the tool's reason (None when the change is comments only)."""
        # Return the tool's reason string, or None when only comments changed.
        return tool.compare(name, old, new)

    # Helper that exercises the tool's directory mode, including exit status and file permissions.
    def run_dirs(self, name, old, new, new_mode=None):
        """Run the whole tool on two temporary directories and return its exit status."""
        # A temporary root holding an old and a new folder; removed afterwards.
        with tempfile.TemporaryDirectory() as root:
            # Loop over the two sides so both are written the same way.
            for side, text in (('old', old), ('new', new)):
                # Create the side's folder.
                os.makedirs(os.path.join(root, side))
                # Path of the fixture file inside that folder.
                path = os.path.join(root, side, name)
                # Open for writing as UTF-8.
                with open(path, 'w', encoding='utf-8') as handle:
                    # Write the fixture text.
                    handle.write(text)
                # Normal permissions (rw-r--r--) so only an explicit mode change can differ.
                os.chmod(path, 0o644)
            # Only when the caller asked for a different mode on the new copy.
            if new_mode:
                # Apply that mode to the new file (used to prove a changed executable bit is caught).
                os.chmod(os.path.join(root, 'new', name), new_mode)
            # Run the tool as the command line would (first argument is the program name) and return its exit status.
            return tool.main(['x', os.path.join(root, 'old'), os.path.join(root, 'new')])


# Protects the Python rules of the comment-only checker: the whole sweep's safety proof depends on it.
# If it wrongly passed a code change, a comment sweep could ship a behaviour change; if it wrongly failed comments, the sweep would be blocked.
class PythonCases(Base):
    """Python is compared through its syntax tree."""

    # Scenario: add a comment, a header comment and a reworded docstring. Failure means ordinary sweep edits would be rejected.
    def test_comments_and_docstrings_pass(self):
        """Adding comments and rewriting a docstring changes nothing."""
        # Insert a comment line above 'total' and reword the docstring.
        new = PY.replace('    total', '    # Add them.\n    total').replace('Add two numbers.', 'Adds the two numbers.')
        # Also add a comment line at the very top of the file.
        new = '# A header comment.\n' + new
        # The checker must report no difference (None).
        self.assertIsNone(self.check('a.py', PY, new))

    # Scenario: a trailing comment on a code line. Failure means short end-of-line notes would be rejected.
    def test_trailing_comment_passes(self):
        """A comment at the end of a code line passes."""
        # Append '# sum' to a code line; expect no difference.
        self.assertIsNone(self.check('a.py', PY, PY.replace('a + b\n', 'a + b  # sum\n')))

    # Scenario: a number changes from 1 to 2. Failure means a real code change would slip through.
    def test_changed_constant_fails(self):
        """A changed number is caught."""
        # Both texts get an extra assignment, differing only in the value; expect a reported difference.
        self.assertIsNotNone(self.check('a.py', PY + 'x = 1\n', PY + 'x = 2\n'))

    # Scenario: + becomes -. Failure means operator edits would slip through.
    def test_changed_operator_fails(self):
        """A changed operator is caught."""
        # Swap the operator; expect a reported difference.
        self.assertIsNotNone(self.check('a.py', PY, PY.replace('a + b', 'a - b')))

    # Scenario: a comment line is typed inside a triple-quoted string. That is not a comment, it changes the string's value. Failure would let a sweep alter data.
    def test_text_added_in_multiline_string_fails(self):
        """Text (even a comment) added inside a multi-line string changes the string."""
        # Insert a '# note' line inside the string; expect a reported difference.
        self.assertIsNotNone(self.check('a.py', PY, PY.replace('one\ntwo', 'one\n# note\ntwo')))

    # Scenario: a statement is deleted. Failure means removed code would pass as comments-only.
    def test_removed_line_fails(self):
        """A removed statement is caught."""
        # Remove the 'total = ...' line; expect a reported difference.
        self.assertIsNotNone(self.check('a.py', PY, PY.replace('    total = a + b\n', '')))

    # Scenario: the interpreter in the shebang line changes. Failure means a script could be switched to another interpreter unnoticed.
    def test_changed_shebang_fails(self):
        """The shebang may not change."""
        # A small script with a shebang.
        old = '#!/usr/bin/env python3\nx = 1\n'
        # Change python3 to python; expect a reported difference.
        self.assertIsNotNone(self.check('a.py', old, old.replace('python3', 'python')))

    # Scenario: a docstring-only body versus 'pass'. Both are the same program, so the sweep may add or remove such docstrings.
    def test_docstring_removal_leaves_pass(self):
        """A function holding only a docstring equals one holding only pass (same program)."""
        # Expect no difference.
        self.assertIsNone(self.check('a.py', 'def f():\n    """Doc."""\n', 'def f():\n    pass\n'))

    # Scenario: the whole tool run on directories. Failure means the exit status that scripts rely on is wrong.
    def test_directory_run_exit_codes(self):
        """The whole tool exits 0 for a comment edit and 1 for a code edit."""
        # A leading comment only: exit status 0 (success).
        self.assertEqual(0, self.run_dirs('a.py', PY, '# note\n' + PY))
        # A changed operator: exit status 1 (failure).
        self.assertEqual(1, self.run_dirs('a.py', PY, PY.replace('a + b', 'a * b')))

    # Scenario: identical text but the new file is executable. Failure means a permission change could slip through a comment sweep.
    def test_mode_change_fails(self):
        """A changed executable bit fails even when the text is the same."""
        # Mode 0o755 (octal) adds the execute bit; expect failure status 1.
        self.assertEqual(1, self.run_dirs('a.py', PY, PY, 0o755))


# Swift tests need the swiftc compiler's scanner; skip them where it is absent.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
# Protects the Swift rules of the checker (comments stripped by a real scanner, strings kept).
# Failure would let real Swift changes pass or block ordinary comment edits.
class SwiftCases(Base):
    """Swift is compared with comments stripped by a real scanner."""

    # Scenario: doc comment and nested block comment added. Failure means normal Swift documentation would be rejected.
    def test_comments_pass(self):
        """Line, doc and nested block comments pass."""
        # Add /// and a nested /* */ comment before func, and a // line before return.
        new = SWIFT.replace('func add', '/// Adds.\n/* outer /* nested */ still */\nfunc add').replace('return', '// sum\n    return')
        # Expect no difference.
        self.assertIsNone(self.check('a.swift', SWIFT, new))

    # Scenario: // inside a string is text. Failure means URLs in strings could be edited unnoticed, or comments wrongly rejected.
    def test_comment_marks_inside_strings_are_code(self):
        """`//` inside a string is not a comment, so changing it fails."""
        # A string containing a URL with //.
        old = 'let u = "http://x"\n'
        # Adding a real comment line passes.
        self.assertIsNone(self.check('a.swift', old, '// c\n' + old))
        # Changing the URL text must be caught.
        self.assertIsNotNone(self.check('a.swift', old, 'let u = "http://y"\n'))

    # Scenario: a comment line typed inside a multi-line string literal. Failure means string contents could change unnoticed.
    def test_text_in_multiline_string_fails(self):
        """Text added inside a multi-line string fails."""
        # Insert a '// added' line inside the literal; expect a reported difference.
        self.assertIsNotNone(self.check('a.swift', SWIFT, SWIFT.replace('hello', 'hello\n    // added')))

    # Scenario: string interpolation \( ) holds code, and raw strings #"..."# keep their text. Failure means comments in code are mishandled or string text goes unchecked.
    def test_interpolation_and_raw_strings(self):
        """Comments inside an interpolation are comments; raw strings keep their text."""
        # One normal interpolated string and one raw string with interpolation.
        old = 'let a = "x\\(1 + 2)y"\nlet b = #"q"\\#(1)"#\n'
        # A block comment inside the interpolation is a real comment: no difference.
        self.assertIsNone(self.check('a.swift', old, old.replace('1 + 2', '1 /* c */ + 2')))
        # Changing the interpolated expression is a code change: reported.
        self.assertIsNotNone(self.check('a.swift', old, old.replace('1 + 2', '1 + 3')))
        # Changing the raw string's text is a code change: reported.
        self.assertIsNotNone(self.check('a.swift', old, old.replace('#"q"', '#"r"')))

    # Scenario: + becomes - in Swift. Failure means operator edits could pass.
    def test_changed_operator_fails(self):
        """A changed operator fails."""
        # Expect a reported difference.
        self.assertIsNotNone(self.check('a.swift', SWIFT, SWIFT.replace('a + b', 'a - b')))

    # Scenario: an import line is removed. Failure means deleted code could pass.
    def test_removed_line_fails(self):
        """A removed statement fails."""
        # Remove the import; expect a reported difference.
        self.assertIsNotNone(self.check('a.swift', SWIFT, SWIFT.replace('import Foundation\n', '')))


# Shell tests need zsh to run its syntax check (zsh -n); skip without it.
@unittest.skipUnless(shutil.which('zsh'), 'zsh is needed')
# Protects the shell rules: only whole-line comments may change, because a trailing # in zsh can alter a command.
# Failure would let a shell script's behaviour change in a sweep.
class ShellCases(Base):
    """Shell files may only gain or lose whole-line comments."""

    # Scenario: a whole-line comment above a command. Failure means normal shell commenting would be rejected.
    def test_whole_line_comments_pass(self):
        """A comment line added above a command passes."""
        # Insert '# Stop on errors.' above set -eu; expect no difference.
        self.assertIsNone(self.check('a.zsh', SHELL, SHELL.replace('set -eu', '# Stop on errors.\nset -eu')))

    # Scenario: a string's text changes. Failure means shell strings could change unnoticed.
    def test_changed_string_fails(self):
        """A changed string is code."""
        # Change hello to goodbye; expect a reported difference.
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL.replace('hello', 'goodbye')))

    # Scenario: the shebang interpreter changes. Failure means a shell script could change shell unnoticed.
    def test_changed_shebang_fails(self):
        """The shebang may not change."""
        # Change /bin/zsh to /bin/bash; expect a reported difference.
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL.replace('/bin/zsh', '/bin/bash')))

    # Scenario: a trailing comment on a shell line. The project rule is whole-line comments only in shell, so this must fail.
    def test_trailing_comment_fails(self):
        """A trailing comment changes a code line, so it fails (own-line comments only)."""
        # Append '# x' to a command; expect a reported difference.
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL.replace('set -eu', 'set -eu  # x')))

    # Scenario: a # line inside a here-document is output text. Failure means script output could change unnoticed.
    def test_hash_line_in_heredoc_is_content(self):
        """A `#` line inside a here-document is text the script prints."""
        # A script whose here-document body is the word 'body'.
        old = '#!/bin/zsh\ncat <<EOF\nbody\nEOF\n'
        # Turn the body into '# body'; that changes printed text, so a difference is expected.
        self.assertIsNotNone(self.check('a.zsh', old, old.replace('body', '# body')))

    # Scenario: <<< is a here-string, not a here-document, so later # lines are real comments. Failure means comments after <<< are wrongly rejected.
    def test_here_string_is_not_a_here_document(self):
        """`<<<` feeds a string; comment lines after it are still plain comments."""
        # A script using a here-string, then a print.
        old = '#!/bin/zsh\ncat <<< "x"\nprint ok\n'
        # Add a comment above 'print ok'; expect no difference.
        self.assertIsNone(self.check('a.zsh', old, old.replace('print ok', '# note\nprint ok')))

    # Scenario: the new text is invalid zsh. Failure means a syntax-breaking edit could pass.
    def test_syntax_error_fails(self):
        """A comment edit that breaks zsh -n fails."""
        # Append a comment and an unterminated 'if'; zsh -n rejects it, so a difference is expected.
        self.assertIsNotNone(self.check('a.zsh', SHELL, SHELL + '# fine\nif true; then\n'))


# Protects the C rules (comments stripped, string contents kept). Failure would let C changes pass or reject normal comments.
class CCases(Base):
    """C comments are stripped and strings are respected."""

    # Scenario: block and line comments added. Failure means normal C commenting would be rejected.
    def test_comments_pass(self):
        """Block and line comments pass."""
        # Add /* sum */ before return and a // line before int add; expect no difference.
        self.assertIsNone(self.check('a.c', C, C.replace('return', '/* sum */ return').replace('int add', '// add\nint add')))

    # Scenario: // inside a C string is text. Failure means string edits could pass as comments.
    def test_string_with_slashes_is_code(self):
        """`//` inside a string is text."""
        # Change the string's 'a' to 'b'; expect a reported difference.
        self.assertIsNotNone(self.check('a.c', C, C.replace('a // not', 'b // not')))

    # Scenario: + becomes - in C. Failure means operator edits could pass.
    def test_changed_operator_fails(self):
        """A changed operator fails."""
        # Expect a reported difference.
        self.assertIsNotNone(self.check('a.c', C, C.replace('a + b', 'a - b')))


# Protects the command-line wrapper over git refs: comparing a ref with itself must succeed with nothing changed.
class GitCases(unittest.TestCase):
    """The tool compares two git refs and reports the exit status."""

    # Scenario: run the real tool on HEAD against HEAD. Failure means the git mode is broken or reports phantom changes.
    def test_same_ref_has_no_changes(self):
        """HEAD against HEAD passes with nothing changed."""
        # Run the tool in a child process from the project root so its git commands find the repository.
        run = subprocess.run(['/usr/bin/python3', str(TOOL), 'HEAD', 'HEAD'], capture_output=True, text=True,
                             cwd=str(TOOL.parents[2]))
        # Exit status 0; the message shows the tool's own output if it fails.
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)
        # The summary line must say zero files were changed.
        self.assertIn('0 changed file(s) checked', run.stdout)


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
