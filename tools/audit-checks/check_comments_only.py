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
# ast parses Python source into a syntax tree, so two versions can be compared without comments or layout (https://docs.python.org/3/library/ast.html).
import ast
# os: file names, folder walking and permission bits (https://docs.python.org/3/library/os.html).
import os
# re: regular expressions, used to find coding lines and here-document markers (https://docs.python.org/3/library/re.html).
import re
# shutil.which finds the zsh program on the PATH (https://docs.python.org/3/library/shutil.html).
import shutil
# subprocess runs git and zsh (https://docs.python.org/3/library/subprocess.html).
import subprocess
# sys: command-line arguments and exit status (https://docs.python.org/3/library/sys.html).
import sys
# tempfile makes a throw-away file for 'zsh -n' (https://docs.python.org/3/library/tempfile.html).
import tempfile

# File extensions this tool compares; changes to any other type are only counted.
CHECKED = ('.py', '.swift', '.zsh', '.command', '.c')
# Folders skipped when two directories are compared (git data, caches, build output).
SKIP_DIRS = {'.git', '__pycache__', 'build', 'node_modules'}


# ---------------------------------------------------------------- Python

# Input: a parsed module. Output: the same tree with docstrings removed; it is changed in place.
def _strip_docstrings(tree):
    """Remove the docstring from every module, class and function body (in place); empty bodies get `pass`."""
    # ast.walk visits every node of the tree, including nested functions and classes.
    for node in ast.walk(tree):
        # Only modules, classes and functions can have docstrings.
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            # Skip every other kind of node.
            continue
        # The list of statements inside the node.
        body = node.body
        # A docstring is a first statement that is just a string constant.
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            # Remove the docstring statement.
            del body[0]
            # A body must not be empty.
            if not body:
                # Put a 'pass' in so the tree stays valid; both versions get the same, so they still compare equal.
                body.append(ast.Pass())
    # Hand back the edited tree.
    return tree


def _python_special_lines(text):
    """The shebang line and any `coding:` line among the first two lines, which must never change."""
    # Only the first two lines can hold a shebang or a coding declaration (PEP 263).
    lines = text.split('\n')[:2]
    # Collected (line number, text) pairs.
    picked = []
    # enumerate gives the line number.
    for number, line in enumerate(lines):
        # Line 0 starting with '#!' is the shebang; otherwise a comment containing 'coding:' or 'coding=' and a name is an encoding declaration.
        if (number == 0 and line.startswith('#!')) or re.match(r'^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+', line):
            # Remember it, with its position, so moving it also counts as a change.
            picked.append((number, line))
    # The protected lines.
    return picked


def compare_python(old, new):
    """Return a reason string when the two Python sources differ beyond comments and docstrings, else None."""
    # These lines change how Python runs the file, so they may not differ.
    if _python_special_lines(old) != _python_special_lines(new):
        # Failure reason.
        return 'the shebang or encoding line changed'
    # Parse the old text; it may not parse if the repository already holds a broken file.
    try:
        # Parse, then drop docstrings.
        old_tree = _strip_docstrings(ast.parse(old))
    # Report where parsing failed.
    except SyntaxError as error:
        # Failure reason for the old text.
        return f'the old version does not parse ({error.msg}, line {error.lineno})'
    # Same for the new text.
    try:
        # Parse, then drop docstrings.
        new_tree = _strip_docstrings(ast.parse(new))
    # Report where parsing failed.
    except SyntaxError as error:
        # Failure reason for the new text.
        return f'the new version does not parse ({error.msg}, line {error.lineno})'
    # ast.dump turns a tree into text; include_attributes=False leaves out line and column numbers, so only structure is compared. Any real code change shows up here.
    if ast.dump(old_tree, include_attributes=False) != ast.dump(new_tree, include_attributes=False):
        # Failure reason.
        return 'the code differs (the syntax trees are not equal once docstrings are removed)'
    # None means the files match apart from comments and docstrings.
    return None


# ---------------------------------------------------------------- Swift and C

# Input: source text; swift=True for Swift, False for C. Output: the code with comments removed and whitespace collapsed, strings kept as written.
def strip_comments(text, swift):
    """Remove comments from Swift (swift=True) or C source; keep strings verbatim; collapse other whitespace."""
    # Pieces of the output, joined at the end.
    out = []
    # Total length, used by every scanner below.
    length = len(text)

    def space():
        """Emit one space unless the output already ends with one."""
        # Avoid doubled spaces.
        if out and out[-1] == ' ':
            # Already ends with a space.
            return
        # Write one space.
        out.append(' ')

    def skip_block(i):
        """Skip a block comment starting at i (nested in Swift); return the index after it."""
        # Nesting depth: Swift allows block comments inside block comments.
        depth = 1
        # Step over the opening '/*'.
        i += 2
        # Loop until the comment closes or the text ends.
        while i < length and depth > 0:
            # Swift only: a nested comment opens.
            if swift and text.startswith('/*', i):
                # One level deeper.
                depth += 1
                # Step over '/*'.
                i += 2
            # A comment closes.
            elif text.startswith('*/', i):
                # One level shallower.
                depth -= 1
                # Step over '*/'.
                i += 2
            # Any other character.
            else:
                # Next character.
                i += 1
        # Index just after the comment.
        return i

    def string(i, hashes, multi):
        """Copy a Swift string literal starting at its opening quote; return the index after its end."""
        # The opening and closing quote: three quotes for a multi-line string, one otherwise.
        quote = '"""' if multi else '"'
        # A raw string #"..."# closes with the quote followed by the same number of '#'.
        closing = quote + '#' * hashes
        # Where the piece being copied begins.
        start = i
        # Step over the opening quote.
        i += len(quote)
        # Scan to the closing quote.
        while i < length:
            # Found the end.
            if text.startswith(closing, i):
                # Step over it.
                i += len(closing)
                # Copy the string text verbatim (so changes inside strings are caught).
                out.append(text[start:i])
                # Done.
                return i
            # A backslash escape (with the raw-string hashes, if any).
            if text[i] == '\\' and text.startswith('#' * hashes, i + 1):
                # Index of the character after the escape marker.
                after = i + 1 + hashes
                # '\(' starts an interpolation: Swift code embedded in the string.
                if after < length and text[after] == '(':
                    # An interpolation: keep the text so far, then scan the code inside as code.
                    # Copy the string text so far including the '\('.
                    out.append(text[start:after + 1])
                    # Scan the embedded code as code (comments inside it are stripped); it stops at the matching ')'.
                    i = code(after + 1, True)
                    # The rest of the string starts at that ')'.
                    start = i
                    # Carry on scanning the string.
                    continue
                # Any other escape: skip the escaped character.
                i = after + 1
                # Carry on.
                continue
            # A one-line string cannot contain a raw newline.
            if not multi and text[i] == '\n':
                # Stop; the compiler would reject such code anyway.
                break  # an unterminated one-line string: stop, the compiler would reject it
            # Next character.
            i += 1
        # Copy whatever remains (used for an unterminated string).
        out.append(text[start:i])
        # Index where scanning should resume.
        return i

    def c_string(i, quote):
        """Copy a C string or character literal; return the index after it."""
        # Start of the literal.
        start = i
        # Step over the opening quote.
        i += 1
        # Scan to the closing quote or the end of the line.
        while i < length and text[i] != quote and text[i] != '\n':
            # A backslash escapes the next character, so skip two.
            i += 2 if text[i] == '\\' else 1
        # Step over the closing quote.
        i += 1
        # Copy the literal verbatim.
        out.append(text[start:i])
        # Resume after it.
        return i

    def code(i, interpolation):
        """Scan code from i. Inside an interpolation stop at the matching `)` and return its index."""
        # Bracket depth inside an interpolation, to find its own closing ')'.
        depth = 0
        # Scan every character.
        while i < length:
            # Current character.
            ch = text[i]
            # Line comment (Swift and C).
            if text.startswith('//', i):
                # Skip to the end of the line.
                while i < length and text[i] != '\n':
                    # Next character.
                    i += 1
                # A comment counts as whitespace.
                space()
            # Block comment.
            elif text.startswith('/*', i):
                # Skip it.
                i = skip_block(i)
                # Counts as whitespace.
                space()
            # Ordinary whitespace.
            elif ch.isspace():
                # Collapse it.
                space()
                # Next character.
                i += 1
            # Swift string start: a quote, or '#' that may begin a raw string.
            elif swift and (ch == '"' or ch == '#'):
                # Count the leading '#' characters.
                hashes = 0
                # Count them.
                while text.startswith('#', i + hashes):
                    # One more.
                    hashes += 1
                # Index after the hashes.
                j = i + hashes
                # Hashes followed by a quote make a string.
                if j < length and text[j] == '"':
                    # Copy the string; a triple quote means multi-line.
                    i = string(i, hashes, text.startswith('"""', j))
                # Just a '#' (such as a compiler directive).
                else:
                    # Keep it as code.
                    out.append(ch)
                    # Next character.
                    i += 1
            # C string or character literal.
            elif not swift and ch in '"\'':
                # Copy it verbatim.
                i = c_string(i, ch)
            # Ordinary code character.
            else:
                # Track brackets only inside a string interpolation.
                if interpolation:
                    # Opening bracket.
                    if ch == '(':
                        # One level deeper.
                        depth += 1
                    # Closing bracket.
                    elif ch == ')':
                        # This one closes the interpolation.
                        if depth == 0:
                            # Hand back its index to the string scanner.
                            return i
                        # One level shallower.
                        depth -= 1
                # Keep the character.
                out.append(ch)
                # Next character.
                i += 1
        # End of text reached.
        return i

    # Scan the whole text as code.
    code(0, False)
    # Join the pieces and trim the ends.
    return ''.join(out).strip()


def compare_stripped(old, new, swift):
    """Return a reason when two Swift or C sources differ beyond comments, else None."""
    # Strip comments from both texts.
    first_old, first_new = strip_comments(old, swift), strip_comments(new, swift)
    # Equal means only comments or spacing changed.
    if first_old == first_new:
        # Pass.
        return None
    # Point at the first differing character so a person can find it.
    # Index of the first difference.
    position = 0
    # Advance while the texts agree.
    while position < min(len(first_old), len(first_new)) and first_old[position] == first_new[position]:
        # Next character.
        position += 1
    # Failure reason showing about 50 characters around the difference.
    return ('the code differs beyond comments near: old "%s" / new "%s"'
            % (first_old[max(0, position - 20):position + 30], first_new[max(0, position - 20):position + 30]))


# ---------------------------------------------------------------- Shell

# Input: the shell text. Output: one True/False per line. This is a light scanner, not a full zsh parser: it errs towards calling lines protected.
def shell_protected(text):
    """For each line, True when it is content (not a plain line): inside a here-document, a multi-line quote, or
    a continuation of a line that ended with a backslash. Whole-line `#` comments are only meaningful when False."""
    # Split into lines.
    lines = text.split('\n')
    # The answer, one entry per line.
    protected = []
    # Which quote character is open across lines (single or double), or None.
    quote = None  # None, "'" or '"'
    # Here-document end markers still waiting for their closing line.
    heredocs = []  # delimiters waiting for their closing line
    # True when the previous line ended with a backslash.
    continued = False
    # Walk the lines in order.
    for line in lines:
        # Inside a here-document every line is content.
        if heredocs:
            # Mark it protected.
            protected.append(True)
            # The closing marker line ends the here-document.
            if line.strip() == heredocs[0]:
                # Remove the marker.
                heredocs.pop(0)
            # Next line.
            continue
        # Lines inside an open quote or after a backslash are content.
        protected.append(quote is not None or continued)
        # Reset; set again below if this line ends in a backslash.
        continued = False
        # Position and length for the character scan.
        i, size = 0, len(line)
        # Scan the line.
        while i < size:
            # Current character.
            ch = line[i]
            # Outside quotes.
            if quote is None:
                # Backslash outside quotes.
                if ch == '\\':
                    # At the end of the line it continues the line.
                    if i + 1 == size:
                        # Remember for the next line.
                        continued = True
                    # Skip the backslash and the character it escapes.
                    i += 2
                    # Next character.
                    continue
                # A '#' at the start or after a space or separator starts a comment.
                if ch == '#' and (i == 0 or line[i - 1] in ' \t;|&('):
                    # The rest of the line is a comment.
                    break  # the rest of the line is a comment
                # An opening quote.
                if ch in '\'"':
                    # Remember which.
                    quote = ch
                # A here-string (<<<) is not a here-document.
                elif line.startswith('<<<', i):
                    # Skip it.
                    i += 3
                    # Next character.
                    continue
                # Possible here-document.
                elif line.startswith('<<', i):
                    # Match '<<' or '<<-', then a bare, backslashed or quoted marker word.
                    found = re.match(r'<<-?[ \t]*(?:\\?(\w+)|\'([^\']+)\'|"([^"]+)")', line[i:])
                    # A marker was found.
                    if found:
                        # Remember the marker (the first non-empty group).
                        heredocs.append(next(group for group in found.groups() if group))
                        # Skip past it.
                        i += found.end()
                        # Next character.
                        continue
            # Inside quotes.
            else:
                # A backslash escapes inside double quotes (not inside single quotes).
                if ch == '\\' and quote == '"':
                    # Skip the pair.
                    i += 2
                    # Next character.
                    continue
                # The closing quote.
                if ch == quote:
                    # Leave the quote.
                    quote = None
            # Next character.
            i += 1
    # One flag per line.
    return protected


def shell_content(text):
    """The lines that matter: everything except blank lines and whole-line comments in plain (unprotected) lines."""
    # Split into lines.
    lines = text.split('\n')
    # Which lines are content.
    protected = shell_protected(text)
    # The lines that count.
    kept = []
    # Pair each line with its flag.
    for number, (line, guarded) in enumerate(zip(lines, protected)):
        # The line without outer whitespace.
        stripped = line.strip()
        # Drop blank lines and whole-line comments, but keep the shebang on line 0.
        if not guarded and (stripped == '' or (stripped.startswith('#') and not (number == 0 and stripped.startswith('#!')))):
            # Skip it.
            continue
        # Keep the line exactly as it is.
        kept.append(line)
    # The comparable lines.
    return kept


def compare_shell(old, new):
    """Return a reason when two shell sources differ beyond whole-line comments, else None."""
    # The first line of each text.
    old_first, new_first = old.split('\n')[0], new.split('\n')[0]
    # A shebang may not change.
    if (old_first.startswith('#!') or new_first.startswith('#!')) and old_first != new_first:
        # Failure reason.
        return 'the shebang line changed'
    # The comparable lines of each version.
    old_lines, new_lines = shell_content(old), shell_content(new)
    # They differ: find the first difference for the message.
    if old_lines != new_lines:
        # Walk both lists in step.
        for number in range(max(len(old_lines), len(new_lines))):
            # Old line or an end marker.
            before = old_lines[number] if number < len(old_lines) else '<end of file>'
            # New line or an end marker.
            after = new_lines[number] if number < len(new_lines) else '<end of file>'
            # The first difference.
            if before != after:
                # Failure reason (first 70 characters of each).
                return 'a non-comment line differs: old "%s" / new "%s"' % (before.strip()[:70], after.strip()[:70])
    # Find zsh, if installed.
    zsh = shutil.which('zsh')
    # Only run the syntax check when zsh exists.
    if zsh:
        # Write the new text to a temporary file (delete=False so it can be read after closing).
        with tempfile.NamedTemporaryFile('w', suffix='.zsh', delete=False, encoding='utf-8') as handle:
            # Write the text.
            handle.write(new)
        # Always remove the temporary file.
        try:
            # 'zsh -n' parses without running anything.
            run = subprocess.run([zsh, '-n', handle.name], capture_output=True, text=True)
        # Runs whether or not the check worked.
        finally:
            # Delete the temporary file.
            os.unlink(handle.name)
        # A non-zero status means a syntax error.
        if run.returncode != 0:
            # Failure reason with the start of zsh's message.
            return 'zsh -n rejects the new file: ' + run.stderr.strip()[:200]
    # Pass.
    return None


# ---------------------------------------------------------------- Driver

def compare(path, old, new):
    """Compare one file's texts by its type; return a reason string for a failure or None for a pass."""
    # The file extension in lower case.
    suffix = os.path.splitext(path)[1].lower()
    # Python.
    if suffix == '.py':
        # Compare as Python.
        return compare_python(old, new)
    # Swift.
    if suffix == '.swift':
        # Compare as Swift.
        return compare_stripped(old, new, True)
    # C.
    if suffix == '.c':
        # Compare as C.
        return compare_stripped(old, new, False)
    # Everything else checked is shell (.zsh, .command).
    return compare_shell(old, new)


def git(*args):
    """Run git and return its raw stdout bytes; stop with a message when git fails."""
    # Run git without a shell; capture its output as bytes.
    run = subprocess.run(('git',) + args, capture_output=True)
    # git failed.
    if run.returncode != 0:
        # Stop with git's message (sys.exit with a string prints it and exits non-zero).
        sys.exit('git %s failed: %s' % (' '.join(args[:2]), run.stderr.decode('utf-8', 'replace').strip()))
    # The raw output.
    return run.stdout


def git_pairs(base, head):
    """Yield (path, old_text, new_text, old_mode, new_mode) for each changed checked file between two refs."""
    # List changed files as NUL-separated records, without rename detection, with full hashes.
    raw = git('diff', '--raw', '-z', '--no-renames', '--no-abbrev', base, head).split(b'\0')
    # Position in the list.
    index = 0
    # Records come as a metadata item then a path item; stop at the empty end item.
    while index + 1 < len(raw) and raw[index]:
        # Split ':oldmode newmode oldhash newhash status' into fields.
        meta = raw[index].decode().lstrip(':').split()
        # The path; surrogateescape keeps odd bytes.
        path = raw[index + 1].decode('utf-8', 'surrogateescape')
        # Next record.
        index += 2
        # Unchecked type: report it so it can be counted.
        if os.path.splitext(path)[1].lower() not in CHECKED:
            # All-None marks 'other type'.
            yield path, None, None, None, None
            # Next file.
            continue
        # The four fields wanted.
        old_mode, new_mode, old_sha, new_sha = meta[0], meta[1], meta[2], meta[3]
        # An all-zero hash means the file did not exist on that side.
        old = None if set(old_sha) == {'0'} else git('cat-file', 'blob', old_sha).decode('utf-8', 'replace')
        # Same for the new side.
        new = None if set(new_sha) == {'0'} else git('cat-file', 'blob', new_sha).decode('utf-8', 'replace')
        # Give the caller the texts and modes.
        yield path, old, new, old_mode, new_mode


def tree_files(root):
    """Map relative path to absolute path for every file under root, skipping tool and build folders."""
    # Relative path -> full path.
    found = {}
    # Walk every folder.
    for folder, names, files in os.walk(root):
        # Assigning to names[:] edits the list in place, which stops os.walk entering skipped folders.
        names[:] = [name for name in names if name not in SKIP_DIRS]
        # Each file.
        for name in files:
            # Full path.
            full = os.path.join(folder, name)
            # Store under its path relative to root.
            found[os.path.relpath(full, root)] = full
    # The map.
    return found


def directory_pairs(base, head):
    """Yield the same tuples as git_pairs for two directories (modes are the permission bits)."""
    # The two file maps.
    old_files, new_files = tree_files(base), tree_files(head)
    # Every path on either side, in a fixed order.
    for path in sorted(set(old_files) | set(new_files)):
        # Other types are skipped here (not counted, unlike git mode).
        if os.path.splitext(path)[1].lower() not in CHECKED:
            # Next path.
            continue
        # Start with 'absent' for all four.
        old = new = old_mode = new_mode = None
        # Present in the old tree.
        if path in old_files:
            # Read as UTF-8, replacing bad bytes.
            with open(old_files[path], encoding='utf-8', errors='replace') as handle:
                # The old text.
                old = handle.read()
            # Permission bits as octal text.
            old_mode = '%o' % (os.stat(old_files[path]).st_mode & 0o777)
        # Present in the new tree.
        if path in new_files:
            # Read as UTF-8, replacing bad bytes.
            with open(new_files[path], encoding='utf-8', errors='replace') as handle:
                # The new text.
                new = handle.read()
            # Permission bits as octal text.
            new_mode = '%o' % (os.stat(new_files[path]).st_mode & 0o777)
        # Identical file.
        if old == new and old_mode == new_mode:
            continue  # unchanged file
        # Report the changed file.
        yield path, old, new, old_mode, new_mode


def main(argv):
    """Compare BASE and HEAD and print one line per changed checked file; return the exit status."""
    # Needs exactly two arguments after the program name.
    if len(argv) != 3:
        # Show the usage on standard error.
        print('usage: check_comments_only.py BASE_REF HEAD_REF   (git refs or two directories)', file=sys.stderr)
        # Exit status 2 means a usage error.
        return 2
    # The two things to compare.
    base, head = argv[1], argv[2]
    # Directories if both are folders, otherwise git refs.
    both_dirs = os.path.isdir(base) and os.path.isdir(head)
    # Pick the source of changed files.
    pairs = directory_pairs(base, head) if both_dirs else git_pairs(base, head)
    # Counters for the summary line.
    checked = failed = other = 0
    # Check each changed file.
    for path, old, new, old_mode, new_mode in pairs:
        # The 'other type' marker.
        if old is None and new is None and old_mode is None:
            # Count it.
            other += 1
            # Next file.
            continue
        # One more file checked.
        checked += 1
        # One side missing: added or deleted.
        if old is None or new is None:
            # Fails: a sweep adds and removes no files.
            reason = 'the file was %s (a comment sweep adds and removes no files)' % ('added' if old is None else 'deleted')
        # Permission bits changed.
        elif old_mode != new_mode:
            # Fails, because an executable-bit change is not a comment.
            reason = 'the mode bits changed (%s to %s)' % (old_mode, new_mode)
        # Both sides exist.
        else:
            # Compare by type; None means pass.
            reason = compare(path, old, new)
        # A failure.
        if reason:
            # Count it.
            failed += 1
            # Print the reason.
            print('FAIL %s: %s' % (path, reason))
        # A pass.
        else:
            # Print it.
            print('PASS %s: only comments changed' % path)
    # Summary line.
    print('%d changed file(s) checked, %d failed, %d changed file(s) of other types not checked.' % (checked, failed, other))
    # Exit status: 0 only when nothing failed.
    return 1 if failed else 0


# Run only when started as a program, not when imported.
if __name__ == '__main__':
    # Run main and use its result as the exit status.
    sys.exit(main(sys.argv))
