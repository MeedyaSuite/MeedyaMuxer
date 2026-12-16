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
  1. Only src/engine/music_catalog.py may name the header. A string "User-Agent" (or Swift's forHTTPHeaderField with it)
     anywhere else is a finding: another file must call `music_catalog.user_agent()` instead of typing text.
  2. Outside src/engine/music_catalog.py no string may look like our agent (`MeedyaMuxer/` followed by a digit) or contain the
     contact address.
  3. In src/engine/music_catalog.py the header value must be a name, never a string literal, and CONTACT_URL must be exactly
     `https://github.com/MeedyaSuite`, which contains no `@` (so no e-mail address) and no user name of a person.

Usage: python3 tools/audit-checks/check_user_agent.py [--root PATH]   (exit 0 when clean, 1 when there is a finding)
What this cannot do: it reads text, so a header assembled from pieces typed in two places would not be seen. Accepted.
"""
# io.StringIO turns a string into a file-like object so tokenize can read it (https://docs.python.org/3/library/io.html).
import io
# re holds the scanning patterns (https://docs.python.org/3/library/re.html).
import re
# sys.argv carries the command line and sys.exit sets the exit status.
import sys
# tokenize splits Python source the way the interpreter does, so comments and docstrings can be told from code.
import tokenize
# Path walks the src folder and builds repository-relative names (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path

# The one file allowed to build the header, and the one contact address allowed in it.
# Repository-relative name of the only file that may build the header.
HOME_FILE = 'src/engine/music_catalog.py'
# The one contact address the header may carry: the public organisation page, with no e-mail address and no person's name.
EXPECTED_CONTACT = 'https://github.com/MeedyaSuite'
# A string literal that names the header.
# Matches the quoted words User-Agent in either quote style; IGNORECASE also catches 'user-agent' typed in lower case.
HEADER_NAME = re.compile(r'''["']User-Agent["']''', re.IGNORECASE)
# Swift sets a header with forHTTPHeaderField: "User-Agent" or the same through a variable name.
# Matches the Swift call forHTTPHeaderField: "User-Agent" (any spaces after the colon).
SWIFT_HEADER = re.compile(r'forHTTPHeaderField:\s*"User-Agent"', re.IGNORECASE)
# A hand-typed copy of our own agent.
# Matches 'MeedyaMuxer/' followed by a digit, the start of a hand-typed version string such as MeedyaMuxer/0.24.
OWN_AGENT = re.compile(r'MeedyaMuxer/\d')
# A header whose value is a string literal rather than a name.
# Matches a User-Agent entry whose value starts with a quote, meaning the text was typed in place instead of read from a name.
LITERAL_VALUE = re.compile(r'''["']User-Agent["']\s*:\s*["']''', re.IGNORECASE)


# Python source with comments and docstring-only strings removed, line numbers kept. Strings that are code stay.
# Input: Python source text. Output: the same text with comments cut off and docstring-only lines blanked, so a mention of
# "User-Agent" in documentation is not mistaken for code. Line count is unchanged so reported line numbers stay right.
# If the source cannot be tokenized the original text is returned (a scan of too much beats a scan of nothing).
def python_code(source):
    # Collect the line spans of docstrings: a string statement alone on its own is documentation.
    # Work on a list of lines so single lines can be shortened or blanked.
    lines = source.splitlines()
    # Line numbers (1-based) that belong to a docstring and will be blanked; a set avoids duplicates.
    drop = set()
    # Tokenizing can fail on broken source, so guard it.
    try:
        # tokenize reads comments and strings exactly as Python does.
        # generate_tokens yields one token per piece of source; list() reads them all so the loop below can look back at the previous one.
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    # Broken or oddly indented source: give up cleaning and fall back to the raw text.
    except (tokenize.TokenError, IndentationError):
        # Raw text: line numbers still match, only noise is possible.
        return source
    # Remember the previous significant token to spot a string that starts a statement.
    # The last real token (not a blank-line or comment token); lets the loop tell a string that starts a statement from one inside an expression.
    previous = None
    # Examine each token in source order.
    for token in tokens:
        # A comment token: everything from its column to the end of the line is documentation.
        if token.type == tokenize.COMMENT:
            # Blank the comment text but keep the code before it.
            # token.start is (line number, column), both counted from 1 and 0 respectively.
            row, column = token.start
            # Keep only the text before the comment (list index is row - 1 because lines are numbered from 1).
            lines[row - 1] = lines[row - 1][:column]
        # A string token that comes first on a statement: either a docstring or a bare string expression, neither is code.
        elif token.type == tokenize.STRING and (previous is None or previous.type in (
                tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.NL)):
            # A string that begins a statement and ends the line is a docstring or a bare string: not code.
            # Whatever follows the string on its last line; empty means the string is the whole statement.
            rest = lines[token.end[0] - 1][token.end[1]:].strip()
            # Nothing after the string: treat all its lines as documentation.
            if not rest:
                # Mark every line the string covers, first to last (range end is exclusive, hence + 1).
                drop.update(range(token.start[0], token.end[0] + 1))
        # Blank-line and comment tokens do not count as the previous statement token.
        if token.type not in (tokenize.NL, tokenize.COMMENT):
            # Remember this token for the next loop pass.
            previous = token
    # Rebuild the text, replacing dropped lines with empty ones so line numbers stay stable.
    return '\n'.join('' if number + 1 in drop else line for number, line in enumerate(lines))


# Swift source with // line comments and /* */ block comments removed, line numbers kept.
# Input: Swift source text. Output: the text with block and line comments removed (newlines kept) so line numbers stay right.
def swift_code(source):
    # Block comments become the same number of newlines.
    # Non-greedy match of a block comment; DOTALL lets . cross newlines; the lambda puts back one newline per line that was inside it.
    source = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), source, flags=re.DOTALL)
    # Line comments go to the end of the line (a // inside a string can hide a finding, never invent one).
    # Delete from // to the end of the line.
    return re.sub(r'//[^\n]*', '', source)


# Findings for one file: a list of (line number, what is wrong).
# Input: repository-relative file name and its text. Output: list of (line number, message) findings for that file, applying rules 1-3 from the file header.
# A line number of 0 means the finding concerns the whole file (a missing or wrong CONTACT_URL).
def scan_text(relative, source):
    # Strip comments and docstrings first, choosing the cleaner by file type (.py or Swift).
    code = python_code(source) if relative.endswith('.py') else swift_code(source)
    # Findings for this file.
    found = []
    # Check every remaining line; enumerate(..., 1) numbers lines from 1 like an editor does.
    for number, line in enumerate(code.splitlines(), 1):
        # Inside the one allowed file only the value rule applies.
        if relative == HOME_FILE:
            # Rule 3: the value must be a name.
            # A header written as 'User-Agent': 'text' means the agent text is typed in place.
            if LITERAL_VALUE.search(line):
                # Record it with its line number.
                found.append((number, 'the User-Agent value is a string literal, not the constant'))
        # Every other file: it must not name the header or carry our agent text at all.
        else:
            # Rules 1 and 2.
            # Rule 1: any file other than the home file naming the header.
            if HEADER_NAME.search(line) or SWIFT_HEADER.search(line):
                # Record it, and say what to do instead.
                found.append((number, 'sets or names the User-Agent header: call music_catalog.user_agent() instead'))
            # Rule 2: a hand-typed copy of the agent text or of the contact address.
            if OWN_AGENT.search(line) or EXPECTED_CONTACT in line:
                # Record it.
                found.append((number, 'a hand-typed copy of the agent or its contact address'))
    # File-level check of CONTACT_URL, done once after the line loop.
    if relative == HOME_FILE:
        # Rule 3: the contact address is exactly the public organisation page.
        # Find the assignment CONTACT_URL = '...' at the start of a line (MULTILINE lets ^ match every line) and capture the quoted text.
        match = re.search(r'''^CONTACT_URL\s*=\s*['"]([^'"]*)['"]''', code, re.MULTILINE)
        # The constant is missing altogether.
        if not match:
            # Line 0 marks a whole-file finding.
            found.append((0, 'CONTACT_URL is not defined'))
        # It is defined but is not the approved address, or it contains an at sign (an e-mail address).
        elif match.group(1) != EXPECTED_CONTACT or '@' in match.group(1):
            # Record the wrong contact address.
            found.append((0, 'CONTACT_URL is not exactly ' + EXPECTED_CONTACT))
    # The findings for this file, possibly empty.
    return found


# Scan every .py and .swift file under <root>/src. Returns [(relative path, line, message)].
# Walks src/ under the given repository root and scans every Python and Swift file. Input: root folder. Output: a list of (relative path, line, message).
# Reads files only; unreadable files are skipped.
def scan_repo(root):
    # Accumulated findings across all files.
    results = []
    # rglob('*') visits every file below src recursively; sorted gives a stable output order.
    for path in sorted(Path(root, 'src').rglob('*')):
        # Only Python and Swift source can hold the header.
        if path.suffix not in ('.py', '.swift'):
            # Skip other file types.
            continue
        # Repository-relative name with forward slashes, matching HOME_FILE and the messages.
        relative = path.relative_to(root).as_posix()
        # Reading can fail for permission or race reasons.
        try:
            # errors='ignore' drops undecodable bytes instead of failing, since only plain text patterns matter.
            source = path.read_text(encoding='utf-8', errors='ignore')
        # The file could not be read.
        except OSError:
            # Skip it rather than stop the whole scan.
            continue
        # Add this file's findings, each prefixed with the file name (generator expression).
        results.extend((relative, number, message) for number, message in scan_text(relative, source))
    # All findings.
    return results


# Command line: print findings and exit 1 when there are any.
# Command line entry. Input: arguments after the program name; --root PATH picks another repository. Prints one line per finding and a summary.
# Returns 1 when there is any finding, otherwise 0.
def main(argv):
    # Use the folder after --root if given, otherwise the repository root two levels above this file.
    root = Path(argv[argv.index('--root') + 1]) if '--root' in argv else Path(__file__).resolve().parents[2]
    # Run the scan.
    findings = scan_repo(root)
    # Print each finding.
    for relative, number, message in findings:
        # file:line: message, the layout editors and CI log viewers can turn into links.
        print('%s:%d: %s' % (relative, number, message))
    # Summary line, always printed.
    print('User-Agent check: %d finding(s)' % len(findings))
    # Exit status: 1 when anything was found.
    return 1 if findings else 0


# Run only when executed as a script.
if __name__ == '__main__':
    # Pass everything after the program name; the result becomes the exit status.
    sys.exit(main(sys.argv[1:]))
