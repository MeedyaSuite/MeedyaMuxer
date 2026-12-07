#!/usr/bin/env python3
# Prove that a change to source files touched only comments (and Python docstrings), so a comment sweep changes no behaviour.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Prove that the changed files differ only in comments (B1 comment sweeps must change nothing about behaviour).

Path: tools/audit-checks/check_comments_only.py

Usage: check_comments_only.py BASE HEAD

BASE and HEAD are either two git refs (compared inside the current repository) or two directories. For every changed
file of type .py, .swift, .zsh, .command or .c the tool proves that the two versions are the same program once comments
are taken away. It exits 0 only when every changed file passes, and prints one line per file with the reason for a
failure. Changed files of any other type are only counted. A file that was added or deleted fails (a sweep adds no
files), and so does a file whose mode bits (for example the executable bit) changed.

How each type is compared
  Python   Both versions are parsed with `ast`. The docstring (the first string statement of a module, class or
           function body) is removed from both trees; a body left empty gets `pass` in both. The two `ast.dump` texts
           must be equal. The shebang line and any `coding:` line must be unchanged. A `#` inside a string or f-string
           is part of the string, so text added there changes a constant and fails.
  Swift    Comments (`//`, `///`, nested `/* */`) are stripped by a real scanner that knows ordinary strings with
           `\\( )` interpolation, multi-line `\"\"\"` strings, raw strings `#"..."#` and escapes. Whitespace outside strings
           is collapsed. The two results must be equal, so text added inside a string literal fails.
  Shell    (.zsh, .command) Only WHOLE-LINE comments (first non-blank character is `#`) may be added, removed or
           changed, and blank lines may differ. Every other line must be identical, the shebang must be unchanged,
           and `zsh -n` must accept the new file. A `#` line inside a here-document, a multi-line quoted string or
           after a trailing backslash is content, not a comment, so changing it fails.
  C        `//` and `/* */` comments are stripped (strings and character literals respected), whitespace outside
           strings is collapsed, and the results must be equal.

Limits, said plainly
  * Python docstrings may change freely, so a docstring that the program reads at run time (for example
    `__doc__` used as help text or checked by a test) is not protected. The test suite is the guard there.
  * The Swift and C scanners are not full compilers. A `#if` block, a macro or a preprocessor line is compared as
    text, which is safe (stricter), never looser. Ill-formed code could be mis-scanned.
  * The shell scan is a light quote and here-document tracker, not a full zsh parser. It errs towards failing.
  * Nothing here proves the comments are true or helpful. Only that nothing else moved.
"""
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile

CHECKED = ('.py', '.swift', '.zsh', '.command', '.c')
SKIP_DIRS = {'.git', '__pycache__', 'build', 'node_modules'}


# ---------------------------------------------------------------- Python

def _strip_docstrings(tree):
    """Remove the docstring from every module, class and function body (in place); empty bodies get `pass`."""
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            del body[0]
            if not body:
                body.append(ast.Pass())
    return tree


def _python_special_lines(text):
    """The shebang line and any `coding:` line among the first two lines, which must never change."""
    lines = text.split('\n')[:2]
    picked = []
    for number, line in enumerate(lines):
        if (number == 0 and line.startswith('#!')) or re.match(r'^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+', line):
            picked.append((number, line))
    return picked


def compare_python(old, new):
    """Return a reason string when the two Python sources differ beyond comments and docstrings, else None."""
    if _python_special_lines(old) != _python_special_lines(new):
        return 'the shebang or encoding line changed'
    try:
        old_tree = _strip_docstrings(ast.parse(old))
    except SyntaxError as error:
        return f'the old version does not parse ({error.msg}, line {error.lineno})'
    try:
        new_tree = _strip_docstrings(ast.parse(new))
    except SyntaxError as error:
        return f'the new version does not parse ({error.msg}, line {error.lineno})'
    if ast.dump(old_tree, include_attributes=False) != ast.dump(new_tree, include_attributes=False):
        return 'the code differs (the syntax trees are not equal once docstrings are removed)'
    return None


# ---------------------------------------------------------------- Swift and C

def strip_comments(text, swift):
    """Remove comments from Swift (swift=True) or C source; keep strings verbatim; collapse other whitespace."""
    out = []
    length = len(text)

    def space():
        """Emit one space unless the output already ends with one."""
        if out and out[-1] == ' ':
            return
        out.append(' ')

    def skip_block(i):
        """Skip a block comment starting at i (nested in Swift); return the index after it."""
        depth = 1
        i += 2
        while i < length and depth > 0:
            if swift and text.startswith('/*', i):
                depth += 1
                i += 2
            elif text.startswith('*/', i):
                depth -= 1
                i += 2
            else:
                i += 1
        return i

    def string(i, hashes, multi):
        """Copy a Swift string literal starting at its opening quote; return the index after its end."""
        quote = '"""' if multi else '"'
        closing = quote + '#' * hashes
        start = i
        i += len(quote)
        while i < length:
            if text.startswith(closing, i):
                i += len(closing)
                out.append(text[start:i])
                return i
            if text[i] == '\\' and text.startswith('#' * hashes, i + 1):
                after = i + 1 + hashes
                if after < length and text[after] == '(':
                    # An interpolation: keep the text so far, then scan the code inside as code.
                    out.append(text[start:after + 1])
                    i = code(after + 1, True)
                    start = i
                    continue
                i = after + 1
                continue
            if not multi and text[i] == '\n':
                break  # an unterminated one-line string: stop, the compiler would reject it
            i += 1
        out.append(text[start:i])
        return i

    def c_string(i, quote):
        """Copy a C string or character literal; return the index after it."""
        start = i
        i += 1
        while i < length and text[i] != quote and text[i] != '\n':
            i += 2 if text[i] == '\\' else 1
        i += 1
        out.append(text[start:i])
        return i

    def code(i, interpolation):
        """Scan code from i. Inside an interpolation stop at the matching `)` and return its index."""
        depth = 0
        while i < length:
            ch = text[i]
            if text.startswith('//', i):
                while i < length and text[i] != '\n':
                    i += 1
                space()
            elif text.startswith('/*', i):
                i = skip_block(i)
                space()
            elif ch.isspace():
                space()
                i += 1
            elif swift and (ch == '"' or ch == '#'):
                hashes = 0
                while text.startswith('#', i + hashes):
                    hashes += 1
                j = i + hashes
                if j < length and text[j] == '"':
                    i = string(i, hashes, text.startswith('"""', j))
                else:
                    out.append(ch)
                    i += 1
            elif not swift and ch in '"\'':
                i = c_string(i, ch)
            else:
                if interpolation:
                    if ch == '(':
                        depth += 1
                    elif ch == ')':
                        if depth == 0:
                            return i
                        depth -= 1
                out.append(ch)
                i += 1
        return i

    code(0, False)
    return ''.join(out).strip()


def compare_stripped(old, new, swift):
    """Return a reason when two Swift or C sources differ beyond comments, else None."""
    first_old, first_new = strip_comments(old, swift), strip_comments(new, swift)
    if first_old == first_new:
        return None
    # Point at the first differing character so a person can find it.
    position = 0
    while position < min(len(first_old), len(first_new)) and first_old[position] == first_new[position]:
        position += 1
    return ('the code differs beyond comments near: old "%s" / new "%s"'
            % (first_old[max(0, position - 20):position + 30], first_new[max(0, position - 20):position + 30]))


# ---------------------------------------------------------------- Shell

def shell_protected(text):
    """For each line, True when it is content (not a plain line): inside a here-document, a multi-line quote, or
    a continuation of a line that ended with a backslash. Whole-line `#` comments are only meaningful when False."""
    lines = text.split('\n')
    protected = []
    quote = None  # None, "'" or '"'
    heredocs = []  # delimiters waiting for their closing line
    continued = False
    for line in lines:
        if heredocs:
            protected.append(True)
            if line.strip() == heredocs[0]:
                heredocs.pop(0)
            continue
        protected.append(quote is not None or continued)
        continued = False
        i, size = 0, len(line)
        while i < size:
            ch = line[i]
            if quote is None:
                if ch == '\\':
                    if i + 1 == size:
                        continued = True
                    i += 2
                    continue
                if ch == '#' and (i == 0 or line[i - 1] in ' \t;|&('):
                    break  # the rest of the line is a comment
                if ch in '\'"':
                    quote = ch
                elif line.startswith('<<<', i):
                    i += 3
                    continue
                elif line.startswith('<<', i):
                    found = re.match(r'<<-?[ \t]*(?:\\?(\w+)|\'([^\']+)\'|"([^"]+)")', line[i:])
                    if found:
                        heredocs.append(next(group for group in found.groups() if group))
                        i += found.end()
                        continue
            else:
                if ch == '\\' and quote == '"':
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            i += 1
    return protected


def shell_content(text):
    """The lines that matter: everything except blank lines and whole-line comments in plain (unprotected) lines."""
    lines = text.split('\n')
    protected = shell_protected(text)
    kept = []
    for number, (line, guarded) in enumerate(zip(lines, protected)):
        stripped = line.strip()
        if not guarded and (stripped == '' or (stripped.startswith('#') and not (number == 0 and stripped.startswith('#!')))):
            continue
        kept.append(line)
    return kept


def compare_shell(old, new):
    """Return a reason when two shell sources differ beyond whole-line comments, else None."""
    old_first, new_first = old.split('\n')[0], new.split('\n')[0]
    if (old_first.startswith('#!') or new_first.startswith('#!')) and old_first != new_first:
        return 'the shebang line changed'
    old_lines, new_lines = shell_content(old), shell_content(new)
    if old_lines != new_lines:
        for number in range(max(len(old_lines), len(new_lines))):
            before = old_lines[number] if number < len(old_lines) else '<end of file>'
            after = new_lines[number] if number < len(new_lines) else '<end of file>'
            if before != after:
                return 'a non-comment line differs: old "%s" / new "%s"' % (before.strip()[:70], after.strip()[:70])
    zsh = shutil.which('zsh')
    if zsh:
        with tempfile.NamedTemporaryFile('w', suffix='.zsh', delete=False, encoding='utf-8') as handle:
            handle.write(new)
        try:
            run = subprocess.run([zsh, '-n', handle.name], capture_output=True, text=True)
        finally:
            os.unlink(handle.name)
        if run.returncode != 0:
            return 'zsh -n rejects the new file: ' + run.stderr.strip()[:200]
    return None


# ---------------------------------------------------------------- Driver

def compare(path, old, new):
    """Compare one file's texts by its type; return a reason string for a failure or None for a pass."""
    suffix = os.path.splitext(path)[1].lower()
    if suffix == '.py':
        return compare_python(old, new)
    if suffix == '.swift':
        return compare_stripped(old, new, True)
    if suffix == '.c':
        return compare_stripped(old, new, False)
    return compare_shell(old, new)


def git(*args):
    """Run git and return its raw stdout bytes; stop with a message when git fails."""
    run = subprocess.run(('git',) + args, capture_output=True)
    if run.returncode != 0:
        sys.exit('git %s failed: %s' % (' '.join(args[:2]), run.stderr.decode('utf-8', 'replace').strip()))
    return run.stdout


def git_pairs(base, head):
    """Yield (path, old_text, new_text, old_mode, new_mode) for each changed checked file between two refs."""
    raw = git('diff', '--raw', '-z', '--no-renames', '--no-abbrev', base, head).split(b'\0')
    index = 0
    while index + 1 < len(raw) and raw[index]:
        meta = raw[index].decode().lstrip(':').split()
        path = raw[index + 1].decode('utf-8', 'surrogateescape')
        index += 2
        if os.path.splitext(path)[1].lower() not in CHECKED:
            yield path, None, None, None, None
            continue
        old_mode, new_mode, old_sha, new_sha = meta[0], meta[1], meta[2], meta[3]
        old = None if set(old_sha) == {'0'} else git('cat-file', 'blob', old_sha).decode('utf-8', 'replace')
        new = None if set(new_sha) == {'0'} else git('cat-file', 'blob', new_sha).decode('utf-8', 'replace')
        yield path, old, new, old_mode, new_mode


def tree_files(root):
    """Map relative path to absolute path for every file under root, skipping tool and build folders."""
    found = {}
    for folder, names, files in os.walk(root):
        names[:] = [name for name in names if name not in SKIP_DIRS]
        for name in files:
            full = os.path.join(folder, name)
            found[os.path.relpath(full, root)] = full
    return found


def directory_pairs(base, head):
    """Yield the same tuples as git_pairs for two directories (modes are the permission bits)."""
    old_files, new_files = tree_files(base), tree_files(head)
    for path in sorted(set(old_files) | set(new_files)):
        if os.path.splitext(path)[1].lower() not in CHECKED:
            continue
        old = new = old_mode = new_mode = None
        if path in old_files:
            with open(old_files[path], encoding='utf-8', errors='replace') as handle:
                old = handle.read()
            old_mode = '%o' % (os.stat(old_files[path]).st_mode & 0o777)
        if path in new_files:
            with open(new_files[path], encoding='utf-8', errors='replace') as handle:
                new = handle.read()
            new_mode = '%o' % (os.stat(new_files[path]).st_mode & 0o777)
        if old == new and old_mode == new_mode:
            continue  # unchanged file
        yield path, old, new, old_mode, new_mode


def main(argv):
    """Compare BASE and HEAD and print one line per changed checked file; return the exit status."""
    if len(argv) != 3:
        print('usage: check_comments_only.py BASE_REF HEAD_REF   (git refs or two directories)', file=sys.stderr)
        return 2
    base, head = argv[1], argv[2]
    both_dirs = os.path.isdir(base) and os.path.isdir(head)
    pairs = directory_pairs(base, head) if both_dirs else git_pairs(base, head)
    checked = failed = other = 0
    for path, old, new, old_mode, new_mode in pairs:
        if old is None and new is None and old_mode is None:
            other += 1
            continue
        checked += 1
        if old is None or new is None:
            reason = 'the file was %s (a comment sweep adds and removes no files)' % ('added' if old is None else 'deleted')
        elif old_mode != new_mode:
            reason = 'the mode bits changed (%s to %s)' % (old_mode, new_mode)
        else:
            reason = compare(path, old, new)
        if reason:
            failed += 1
            print('FAIL %s: %s' % (path, reason))
        else:
            print('PASS %s: only comments changed' % path)
    print('%d changed file(s) checked, %d failed, %d changed file(s) of other types not checked.' % (checked, failed, other))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
