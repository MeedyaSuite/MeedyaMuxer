#!/usr/bin/env python3
# Check that the one User-Agent for outside requests is built in one place and says nothing personal (D-244, #391).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Outbound User-Agent consistency check, adapted from MeedyaDL's tools/audit-checks/check_user_agent.py.

Path: tools/audit-checks/check_user_agent.py

WHY: MusicBrainz asks every request to say which app is calling and how to reach its makers, and throttles anonymous
agents. The owner decided (D-244) that the text is `MeedyaMuxer/<version> ( https://github.com/MeedyaSuite )` and
nothing personal, built from ONE constant. Before MeedyaDL had one constant, a hand-typed agent went stale as
"MeedyaDL/0.6" while the app moved on; a type checker cannot see that, so this scan does.

RULES, applied to every .py and .swift file under src/ (comments and docstrings are not code and are skipped):
  1. Only src/music_catalog.py may name the header. A string "User-Agent" (or Swift's forHTTPHeaderField with it)
     anywhere else is a finding: another file must call `music_catalog.user_agent()` instead of typing text.
  2. Outside src/music_catalog.py no string may look like our agent (`MeedyaMuxer/` followed by a digit) or contain the
     contact address.
  3. In src/music_catalog.py the header value must be a name, never a string literal, and CONTACT_URL must be exactly
     `https://github.com/MeedyaSuite`, which contains no `@` (so no e-mail address) and no user name of a person.

Usage: python3 tools/audit-checks/check_user_agent.py [--root PATH]   (exit 0 when clean, 1 when there is a finding)
What this cannot do: it reads text, so a header assembled from pieces typed in two places would not be seen. Accepted.
"""
import io
import re
import sys
import tokenize
from pathlib import Path

# The one file allowed to build the header, and the one contact address allowed in it.
HOME_FILE = 'src/music_catalog.py'
EXPECTED_CONTACT = 'https://github.com/MeedyaSuite'
# A string literal that names the header.
HEADER_NAME = re.compile(r'''["']User-Agent["']''', re.IGNORECASE)
# Swift sets a header with forHTTPHeaderField: "User-Agent" or the same through a variable name.
SWIFT_HEADER = re.compile(r'forHTTPHeaderField:\s*"User-Agent"', re.IGNORECASE)
# A hand-typed copy of our own agent.
OWN_AGENT = re.compile(r'MeedyaMuxer/\d')
# A header whose value is a string literal rather than a name.
LITERAL_VALUE = re.compile(r'''["']User-Agent["']\s*:\s*["']''', re.IGNORECASE)


# Python source with comments and docstring-only strings removed, line numbers kept. Strings that are code stay.
def python_code(source):
    # Collect the line spans of docstrings: a string statement alone on its own is documentation.
    lines = source.splitlines()
    drop = set()
    try:
        # tokenize reads comments and strings exactly as Python does.
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError):
        return source
    # Remember the previous significant token to spot a string that starts a statement.
    previous = None
    for token in tokens:
        if token.type == tokenize.COMMENT:
            # Blank the comment text but keep the code before it.
            row, column = token.start
            lines[row - 1] = lines[row - 1][:column]
        elif token.type == tokenize.STRING and (previous is None or previous.type in (
                tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.NL)):
            # A string that begins a statement and ends the line is a docstring or a bare string: not code.
            rest = lines[token.end[0] - 1][token.end[1]:].strip()
            if not rest:
                drop.update(range(token.start[0], token.end[0] + 1))
        if token.type not in (tokenize.NL, tokenize.COMMENT):
            previous = token
    return '\n'.join('' if number + 1 in drop else line for number, line in enumerate(lines))


# Swift source with // line comments and /* */ block comments removed, line numbers kept.
def swift_code(source):
    # Block comments become the same number of newlines.
    source = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), source, flags=re.DOTALL)
    # Line comments go to the end of the line (a // inside a string can hide a finding, never invent one).
    return re.sub(r'//[^\n]*', '', source)


# Findings for one file: a list of (line number, what is wrong).
def scan_text(relative, source):
    code = python_code(source) if relative.endswith('.py') else swift_code(source)
    found = []
    for number, line in enumerate(code.splitlines(), 1):
        if relative == HOME_FILE:
            # Rule 3: the value must be a name.
            if LITERAL_VALUE.search(line):
                found.append((number, 'the User-Agent value is a string literal, not the constant'))
        else:
            # Rules 1 and 2.
            if HEADER_NAME.search(line) or SWIFT_HEADER.search(line):
                found.append((number, 'sets or names the User-Agent header: call music_catalog.user_agent() instead'))
            if OWN_AGENT.search(line) or EXPECTED_CONTACT in line:
                found.append((number, 'a hand-typed copy of the agent or its contact address'))
    if relative == HOME_FILE:
        # Rule 3: the contact address is exactly the public organisation page.
        match = re.search(r'''^CONTACT_URL\s*=\s*['"]([^'"]*)['"]''', code, re.MULTILINE)
        if not match:
            found.append((0, 'CONTACT_URL is not defined'))
        elif match.group(1) != EXPECTED_CONTACT or '@' in match.group(1):
            found.append((0, 'CONTACT_URL is not exactly ' + EXPECTED_CONTACT))
    return found


# Scan every .py and .swift file under <root>/src. Returns [(relative path, line, message)].
def scan_repo(root):
    results = []
    for path in sorted(Path(root, 'src').rglob('*')):
        if path.suffix not in ('.py', '.swift'):
            continue
        relative = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        results.extend((relative, number, message) for number, message in scan_text(relative, source))
    return results


# Command line: print findings and exit 1 when there are any.
def main(argv):
    root = Path(argv[argv.index('--root') + 1]) if '--root' in argv else Path(__file__).resolve().parents[2]
    findings = scan_repo(root)
    for relative, number, message in findings:
        print('%s:%d: %s' % (relative, number, message))
    print('User-Agent check: %d finding(s)' % len(findings))
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
