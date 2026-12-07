#!/usr/bin/env python3
# Report how much of the code carries comments as standard B1 asks: file header, block comments, line comments.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: it is a developer tool for the B1 comment sweep (the owner's comment standard). Run it to see which
# files still lack a header, block comments or line comments; run its companion check_comments_only.py to prove that a
# commit changed comments and nothing else. It reads source files as text, never runs them, and writes nothing.
# It uses only the Python standard library: argparse (command line), ast (Python syntax tree), tokenize (Python tokens),
# re (regular expressions), io, os and sys. See https://docs.python.org/3/library/ast.html and
# https://docs.python.org/3/library/tokenize.html .
"""Measure comment coverage against standard B1 (file header, block comment per function and class, comment per line).

Path: tools/audit-checks/check_comment_coverage.py

Usage: check_comment_coverage.py [--paths PATH ...] [--min-line-coverage N | --fail-under N] [--worst N] [--all]

PATH is a file or a folder (default: src, tools, BuildApp.command, Launch.command, relative to the repository). The
types read are .py, .swift, .zsh, .command, .c and .h. By default the tool only reports and exits 0. With
`--min-line-coverage N` (alias `--fail-under N`) it exits 1 when any file's line coverage is below N percent.

What is measured, per file
  (a) HEADER   A comment block in the first 25 lines holding exactly `Copyright © <year or range> MWBM Partners. All
               rights reserved.` and, as well, at least one comment (or Python docstring) line of four or more
               words saying what the file is for.
  (b) DOC      Every function, method, class, struct, enum, protocol, extension and computed property has a block
               comment directly before it (skipping decorator and attribute lines). Python: a docstring, or a
               comment block directly above. Swift: a `///` or `/** */` block. Shell: a `#` block before the function.
               C: a `/* */` or `//` block before the function.
  (c) LINES    Share of "doing" lines that carry a comment on the same line or on the comment line directly above.
               A doing line is a physical line that starts a statement (not a continuation inside brackets or after
               a backslash), is not blank, not a comment, not inside a multi-line string or docstring, not a decorator
               or attribute alone, not a declaration line already counted in (b), and not a lone closer or `else`,
               `try`, `finally`, `fi`, `done`, `}`, `)`, `]`.

Limits, said plainly
  * A heuristic, not a parser for Swift, shell and C. Unusual layouts can be mis-read: a declaration split over
    lines, a function written on the line of its body, a `{` placed on the next line in C, macros.
  * "Directly above" is strict: one comment line covers the single line below it, not the lines after that, and a
    blank line breaks the link. That is the B1 reading ("every line that does something gets its own comment").
  * It checks that a comment EXISTS, never that it is true, useful or educational.
  * Lines inside a multi-line expression (a long call, a dictionary literal) belong to the statement that opened
    them and are not counted separately.
  * Python is read with `tokenize` and `ast`; a file that does not parse is listed as unreadable and not counted.
"""
# argparse reads the command-line options in main(). See https://docs.python.org/3/library/argparse.html .
import argparse
# ast parses Python source into a syntax tree, to find functions, classes and docstrings.
import ast
# io.StringIO lets tokenize read from a string as if it were a file.
import io
# os walks folders and builds file paths.
import os
# re holds the regular expressions that recognise headers, declarations and lines that need no comment.
import re
# sys supplies the command-line arguments and the exit status.
import sys
# tokenize splits Python text into tokens, including comments, which ast discards.
import tokenize

# File extension to language name; only these types are measured. .command files are shell scripts.
EXTENSIONS = {'.py': 'python', '.swift': 'swift', '.zsh': 'shell', '.command': 'shell', '.c': 'c', '.h': 'c'}
# Folders never searched: version-control data, caches, build output and third-party code, none of which is ours to comment.
SKIP_DIRS = {'.git', '__pycache__', 'build', 'node_modules', 'third_party'}
# How many lines at the top of a file may hold the header.
HEADER_LINES = 25
# Matches the exact copyright line (the year or a year range, and the owner's name) that every header must contain; the en dash or hyphen are both accepted in a range.
COPYRIGHT = re.compile(r'Copyright © (\d{4}(?:[–-]\d{4})?) MWBM Partners\. All rights reserved\.')
# Lines that are NOT counted as doing something, so they need no comment: lone closers, else, try/finally/do/then, shell block ends and lone decorators or attributes.
NON_DOING = [
    re.compile(r'^[\]\)\}]+[,;:)]*$'),
    re.compile(r'^(?:\}\s*)?else\s*[:{]?$'),
    re.compile(r'^(?:try|finally|do|then)\s*[:{]?$'),
    re.compile(r'^(?:fi|done|esac|;;|\{|\}|\))$'),
    re.compile(r'^@[\w.]+(?:\(.*\))?$'),
]
# Regular-expression text matching any run of Swift declaration modifiers (public, static, override and so on), optionally with a scope such as private(set); shared by the two Swift patterns below.
MODIFIERS = (r'(?:(?:public|private|fileprivate|internal|open|final|static|class|override|mutating|nonmutating|nonisolated|'
             r'convenience|required|indirect|lazy|dynamic|weak|unowned|prefix|postfix|infix)(?:\([^)]*\))?\s+)*')
# Matches the start of a Swift declaration (func, init, class, struct, enum, protocol, extension, actor ...) after any attributes and modifiers; used to find declarations that need a doc comment.
SWIFT_DECL = re.compile(r'^(?:@[\w.]+(?:\([^)]*\))?\s+)*' + MODIFIERS +
                        r'(?:func|init|deinit|subscript|class|struct|enum|protocol|extension|actor)\b')
# Matches a Swift computed property written as 'var name: Type {' (a body but no '=' value), which also needs a doc comment.
SWIFT_BODY_VAR = re.compile(r'^(?:@[\w.]+(?:\([^)]*\))?\s+)*' + MODIFIERS + r'var\s+\w+\s*:[^={]*\{\s*$')
# Matches the start of a shell function in either style: 'function name' or 'name()'.
SHELL_FUNC = re.compile(r'^(?:function\s+[\w:.-]+|[\w:.-]+\s*\(\s*\))')
# Matches a C function head: a type and name followed by an opening bracket and no semicolon (so prototypes are skipped).
C_FUNC = re.compile(r'^[A-Za-z_][\w\s\*]*?\b[A-Za-z_]\w*\s*\([^;]*$')


# One physical line of a source file after classification.
# Attributes: kind (blank, comment, code or string), trail (a comment follows code on the same line), cont (the line continues an earlier statement), code (the code text with strings blanked), doc (a Swift doc comment line).
class Line:
    """What one physical line is: kind is blank, comment, code or string; trail says a comment ends a code line."""

    # Default arguments describe a blank line; the scanners overwrite them as they learn more.
    def __init__(self, kind='blank', trail=False, cont=False, code='', doc=False):
        """Store the classification of the line."""
        # Store the classification of the line: one tuple assignment sets all five attributes (kind, trail, cont, code, doc).
        self.kind, self.trail, self.cont, self.code, self.doc = kind, trail, cont, code, doc


# Section: scanners. There is one per language family; each returns one Line per physical line of the file.
# ---------------------------------------------------------------- scanners

# Classify each line of Swift or C text by walking it character by character, because a // inside a string is not a comment and a string can span lines.
# Input: the whole text and whether it is Swift. Output: a list of Line objects, each with its brace depth (line.brace) recorded. Never raises.
def scan_c_like(text, swift):
    """Classify each line of Swift or C text; also record brace depth at the start of each line in `.brace`."""
    # Split the text into physical lines so the list index is the line number minus one.
    lines = text.split('\n')
    # Create one blank Line object per physical line; the scan below overwrites it.
    result = [Line() for _ in lines]
    # Give every line a brace depth attribute before the scan starts.
    for line in result:
        # Zero until the scan sets it: brace depth is how the C scan tells top-level functions from nested code.
        line.brace = 0
    # Stack of open string states: ('string', hash count, multi-line?) while inside a string, ('interp', depth) while inside a Swift \( ) interpolation.
    stack = []  # frames: ('string', hashes, multi) or ('interp', depth)
    # Nesting depth of /* */ block comments (Swift allows nesting).
    block = 0  # block comment nesting depth
    # Whether the current block comment is a /** */ documentation comment.
    block_doc = False
    # Running counts of open round/square brackets and open braces; chained assignment sets both to 0.
    brace = paren = 0
    # Walk every physical line; number is the 0-based index, raw is the text.
    for number, raw in enumerate(lines):
        # The Line object that this iteration fills in.
        info = result[number]
        # Brace depth when this line starts (used by the C scan to find top-level functions).
        info.brace = brace
        # A line that begins inside brackets is a continuation of a statement, not a new statement.
        info.cont = paren > 0
        # Remember whether this line began inside a string: its text is string content and must not be read as code or comment.
        in_string_at_start = bool(stack) and stack[-1][0] == 'string'
        # Remember whether this line began inside a /* */ comment, so it counts as a comment line even if it holds no // or /*.
        in_block_at_start = block > 0
        # Facts learned on this line: any code characters, any comment text.
        has_code = has_comment = False
        # The code characters of the line, with strings replaced by 'S'.
        code = []
        # A line that begins inside a block comment is a comment line from its first character.
        if in_block_at_start:
            # Record that this line holds comment text.
            has_comment = True
            # It is a documentation line only if the block was opened with /** (the doc form).
            info.doc = block_doc
        # i is the index of the character being read, size is the line length.
        i, size = 0, len(raw)
        # Read the line one character at a time; a character-level scan is needed because // and quotes can occur inside each other.
        while i < size:
            # The character at the current position.
            ch = raw[i]
            # While inside a block comment every character is comment text until the closing marker.
            if block > 0:
                # Note that this line carries comment text.
                has_comment = True
                # Swift block comments nest, so a /* inside one goes a level deeper.
                if swift and raw.startswith('/*', i):
                    # Swift allows nested block comments, so a second opener adds one more level.
                    block += 1
                    # Skip the two characters of the opener so the * is not read again as a closer.
                    i += 2
                # A closing marker ends one level of block comment.
                elif raw.startswith('*/', i):
                    # Leave one level; the comment is finished when the depth is 0.
                    block -= 1
                    # Skip the two characters of the closer.
                    i += 2
                else:
                    # Any other character is plain comment text; step past it.
                    i += 1
                # Return to the top of the while loop without applying the string and code rules to this character.
                continue
            # If the top of the stack is a string, the character belongs to string text (or to an escape, or to its closing quote).
            if stack and stack[-1][0] == 'string':
                # Read the string's hash count and whether it is a triple-quoted one.
                _, hashes, multi = stack[-1]
                # Triple-quoted strings end with three quotes; others with one.
                quote = '"""' if multi else '"'
                # The closing quote followed by the same number of # as the opening one ends the string (Swift raw strings).
                if raw.startswith(quote + '#' * hashes, i):
                    # The closing quote (plus the hashes of a raw string) leaves the string.
                    stack.pop()
                    # Skip the closing quote and hashes so they are not read again.
                    i += len(quote) + hashes
                    # Record 'S' in the code text, so string content never looks like code.
                    code.append('S')
                # A backslash followed by the right number of # and a ( starts an interpolation.
                elif ch == '\\' and raw.startswith('#' * hashes + '(', i + 1):
                    # Enter a Swift string interpolation, \(...), where code is allowed again; depth 0 means no brackets inside it yet.
                    stack.append(('interp', 0))
                    # Skip the backslash, the hashes and the opening bracket.
                    i += 2 + hashes
                # Any other backslash escapes the next character, such as \" which must not end the string.
                elif ch == '\\':
                    # Skip the backslash and the escaped character together.
                    i += 2
                else:
                    # Ordinary string text; step past it.
                    i += 1
                # Return to the top of the while loop; the string text is not code.
                continue
            # Whitespace between tokens does not make the line code by itself.
            if ch.isspace():
                # Collapse runs of whitespace to one space in the saved code text, so patterns can match regardless of indentation.
                if code and code[-1] != ' ':
                    # Record a single space.
                    code.append(' ')
                # Step past the whitespace character.
                i += 1
                # Return to the top of the while loop.
                continue
            # A // starts a line comment: the rest of the line is comment.
            if raw.startswith('//', i):
                # A comment starts here, so this line has comment text.
                has_comment = True
                # Three slashes (but not four) make a Swift doc comment, when no code came first on the line.
                if not has_code and (raw.startswith('///', i) and not raw.startswith('////', i)):
                    # A line whose first non-space text is /// (and not ////) is a Swift documentation comment.
                    info.doc = True
                # Stop scanning: the rest of the line after // is comment text.
                break
            # A /* begins a block comment, possibly closing again on the same line.
            if raw.startswith('/*', i):
                # Start at nesting depth 1.
                block = 1
                # Record that this line has comment text.
                has_comment = True
                # /** (but not the empty /**/) starts a doc block, when it begins the line.
                if not has_code and raw.startswith('/**', i) and not raw.startswith('/**/', i):
                    # Remember the block is a /** documentation block, for the lines that follow.
                    block_doc = True
                    # This first line of the block is a doc line.
                    info.doc = True
                # Any other /* that begins the line is an ordinary block comment.
                elif not has_code:
                    # An ordinary /* block is not documentation.
                    block_doc = False
                # Skip the two opener characters.
                i += 2
                # Return to the top of the while loop to read the comment text as comment.
                continue
            # A non-space character that is not part of a comment: this line has code.
            has_code = True
            # In Swift a quote or a # may start a string (# starts a raw string such as #"..."#).
            if swift and (ch == '"' or ch == '#'):
                # Count the # characters before a quote: Swift raw strings are written #"..."# with matching hashes.
                hashes = 0
                # Scan forward over each # character.
                while raw.startswith('#', i + hashes):
                    # One more hash.
                    hashes += 1
                # Position just after the hashes, where a quote must follow for this to be a string.
                j = i + hashes
                # A quote right after the hashes starts a string; a lone # (such as #if) is just code.
                if j < size and raw[j] == '"':
                    # A triple quote starts a multi-line string; otherwise it is a one-line string.
                    multi = raw.startswith('"""', j)
                    # Push the new string state so later characters are read as string text.
                    stack.append(('string', hashes, multi))
                    # Skip past the opening quote(s) so they are not read again.
                    i = j + (3 if multi else 1)
                    # Return to the top of the while loop.
                    continue
            # In C and shell-like text a quote starts a string that ends at the same quote.
            elif not swift and ch in '"\'':
                # Start just after the opening quote.
                j = i + 1
                # Search for the matching closing quote; running off the line end ends the string too.
                while j < size and raw[j] != ch:
                    # A backslash escapes the next character, so skip two characters there, otherwise one.
                    j += 2 if raw[j] == '\\' else 1
                # Continue after the closing quote.
                i = j + 1
                # Record one 'S' for the whole string so its text cannot look like code.
                code.append('S')
                # Return to the top of the while loop.
                continue
            # Inside an interpolation, count brackets so the closing one ends it.
            if stack and stack[-1][0] == 'interp':
                # In an interpolation an opening bracket nests one level deeper.
                if ch == '(':
                    # Store the new depth (tuples are immutable, so a new one replaces the frame).
                    stack[-1] = ('interp', stack[-1][1] + 1)
                # A closing bracket either ends the interpolation or closes a nested bracket.
                elif ch == ')':
                    # ...at depth 0 ends the interpolation, returning to the string.
                    if stack[-1][1] == 0:
                        # Depth 0: this bracket ends the interpolation and the scan returns to the string text.
                        stack.pop()
                        # Skip the closing bracket.
                        i += 1
                        # Return to the top of the while loop.
                        continue
                    # A nested bracket closed: go back up one level.
                    stack[-1] = ('interp', stack[-1][1] - 1)
            # Round and square brackets count as open statement continuation.
            if ch in '([':
                # An opening round or square bracket: the statement continues on following lines until it closes.
                paren += 1
            # A closing round or square bracket.
            elif ch in ')]':
                # One shallower; max() keeps it from going negative on odd input.
                paren = max(0, paren - 1)
            # Braces are counted separately; their depth tells where a top-level function starts.
            elif ch == '{':
                # An opening brace goes one level deeper.
                brace += 1
            # A closing brace.
            elif ch == '}':
                # One level shallower; max() keeps the depth from going below zero on odd input.
                brace = max(0, brace - 1)
            # Keep the character in the code text.
            code.append(ch)
            # Step to the next character.
            i += 1
            # An unterminated single-line string cannot continue to the next line.
            # An unterminated single-line string cannot continue to the next line.
            # If a one-line string was left open at the end of the line, close it so the next line starts clean.
            if stack and stack[-1][0] == 'string' and not stack[-1][2] and i >= size:
                # Pop the string frame so the next line starts outside a string.
                stack.pop()
        # Choose the kind of this line. A line inside a string with no code is a string line.
        if in_string_at_start and not has_code:
            # The line is only string content, so it is not code and needs no comment.
            info.kind = 'string'
        # A line with code, or one that opens a multi-line string, is a code line.
        elif has_code or (stack and stack[-1][0] == 'string' and not has_comment and not in_string_at_start):
            # Label the line as code.
            info.kind = 'code'
            # trail is True when the same line also carries a comment after the code.
            info.trail = has_comment
            # Save the code text with strings blanked and spaces collapsed, for the declaration patterns.
            info.code = ''.join(code).strip()
            # A code line is never a documentation comment line.
            info.doc = False
        # No code but some comment text: a comment line.
        elif has_comment:
            # Label the line as a comment.
            info.kind = 'comment'
        else:
            # Otherwise the line is blank, or an empty part of a multi-line string.
            info.kind = 'blank' if not in_string_at_start else 'string'
    # Return the classified lines.
    return result


# Classify each line of shell text. Input: the text. Output: a list of Line objects. Here-document bodies, text inside multi-line quotes and backslash continuations are marked 'string' so they are not counted as code.
def scan_shell(text):
    """Classify each line of shell text; here-document bodies, multi-line quotes and continuations are 'string'."""
    # Split into physical lines.
    lines = text.split('\n')
    # The classified lines are collected here.
    result = []
    # The quote character of the open quote ('single or double'), or None outside quotes.
    quote = None
    # End words of here-documents that have been opened but not yet closed (the word after <<).
    heredocs = []
    # True when the previous line ended with a backslash, so this line continues it.
    continued = False
    # Visit every physical line.
    for raw in lines:
        # A fresh Line object for this physical line.
        info = Line()
        # Add it before any early exit so the result list stays in step with the file's lines.
        result.append(info)
        # While a here-document is open, every line is its data, not shell code.
        if heredocs:
            # Mark the line as string text so it is not counted as code.
            info.kind = 'string'
            # The end word alone on a line closes the here-document.
            if raw.strip() == heredocs[0]:
                # Remove that pending end word.
                heredocs.pop(0)
            # Go to the next line without scanning this one for code.
            continue
        # A line that follows a backslash continues a statement and does not start one.
        info.cont = continued
        # True when this line starts inside a quote that was left open on an earlier line.
        guarded = quote is not None
        # Reset the continuation flag; the scan below sets it again if this line ends with a backslash.
        continued = False
        # The trimmed text, for the blank and comment tests below.
        stripped = raw.strip()
        # A blank line outside a quote stays 'blank'.
        if not guarded and stripped == '':
            # Go to the next line.
            continue
        # A line whose first non-space character is # (and that is not a continuation) is a whole-line comment.
        if not guarded and stripped.startswith('#') and not info.cont:
            # Label it a comment.
            info.kind = 'comment'
            # Go to the next line.
            continue
        # A line inside an open quote is string text; anything else is code.
        info.kind = 'string' if guarded else 'code'
        # Position in the line and its length.
        i, size = 0, len(raw)
        # Where the code ends; shortened below if a trailing comment is found.
        end = size
        # Scan the characters to track quotes, backslashes, comments and here-documents.
        while i < size:
            # The current character.
            ch = raw[i]
            # This branch applies outside any quote.
            if quote is None:
                # A backslash escapes the next character.
                if ch == '\\':
                    # A backslash as the last character joins this line to the next.
                    if i + 1 == size:
                        # Remember that the next line continues this statement.
                        continued = True
                    # Skip the backslash and the character it escapes.
                    i += 2
                    # Go to the next character.
                    continue
                # A # starts a trailing comment only at the start of a word (after space, tab or an operator); inside a word it is just a character.
                if ch == '#' and (i == 0 or raw[i - 1] in ' \t;|&('):
                    # Record that this line has a trailing comment.
                    info.trail = True
                    # The code text ends at the comment.
                    end = i
                    # Stop scanning: the rest of the line is a comment.
                    break
                # A single or double quote opens a quoted string that may span lines.
                if ch in '\'"':
                    # Remember which quote opened it, so only the same quote closes it.
                    quote = ch
                # <<< is a here-string (one word as input), not a here-document, so it does not open a body.
                elif raw.startswith('<<<', i):
                    # Skip the three characters.
                    i += 3
                    # Go to the next character.
                    continue
                # << starts a here-document; the word after it ends the document.
                elif raw.startswith('<<', i):
                    # Read the end word: bare, escaped with a backslash, or inside single or double quotes; <<- also allows tab indentation.
                    found = re.match(r'<<-?[ \t]*(?:\\?(\w+)|\'([^\']+)\'|"([^"]+)")', raw[i:])
                    # Only if a word was found.
                    if found:
                        # Remember the end word: the first group that matched (the other groups are None).
                        heredocs.append(next(group for group in found.groups() if group))
                        # Continue after the end word.
                        i += found.end()
                        # Go to the next character.
                        continue
            # This branch applies inside a quote.
            else:
                # Inside double quotes a backslash escapes the next character; inside single quotes it does not.
                if ch == '\\' and quote == '"':
                    # Skip the backslash and the escaped character.
                    i += 2
                    # Go to the next character.
                    continue
                # The same character as the opening quote closes it.
                if ch == quote:
                    # Back outside any quote.
                    quote = None
            # Step to the next character.
            i += 1
        # For code lines, keep only the part before a trailing comment.
        if info.kind == 'code':
            # Keep only the part before any trailing comment, for later pattern tests.
            info.code = raw[:end].strip()
    # Return the classified lines.
    return result


# Classify each line of Python text with tokenize, which sees comments and multi-line strings that ast cannot.
# Input: the whole text. Output: (list of Line objects, the ast tree). Raises SyntaxError (from ast.parse) or tokenize.TokenError when the text is not valid Python; the caller turns that into 'unreadable'.
def scan_python(text):
    """Classify each line of Python text with tokenize; also return the line numbers of docstring statements."""
    # Split into physical lines.
    lines = text.split('\n')
    # One blank Line per physical line; the tokens fill them in.
    result = [Line() for _ in lines]
    # Parse the text into a syntax tree; invalid code raises here.
    tree = ast.parse(text)
    # Maps the first line of each docstring statement to its last line.
    docs = {}
    # Walk every node of the syntax tree.
    for node in ast.walk(tree):
        # Look at each statement in a node's body (a body is a list in functions, classes, if and loops); other nodes have none.
        for stmt in getattr(node, 'body', []) if isinstance(getattr(node, 'body', None), list) else []:
            # A statement that is only a string constant is a docstring (or a stray string).
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                # Record the docstring's first and last line (end_lineno needs Python 3.8 or later).
                docs[stmt.lineno] = stmt.end_lineno
    # True while no token has been seen yet on the current statement; used to tell a new statement from a continuation.
    at_start = True
    # Bracket depth; it is calculated below but not used for any decision (see the report).
    depth = 0
    # Rows already classified as code, so a second token on the same row does not reset it.
    seen = set()
    # Walk the tokens; generate_tokens reads one line at a time from the string.
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        # Unpack the token: its type, text and start and end positions.
        kind, string, (srow, scol), (erow, _), _ = tok
        # Comment tokens are visible to tokenize though ast discards them.
        if kind == tokenize.COMMENT:
            # The Line for the comment's row (tokens count rows from 1).
            info = result[srow - 1]
            # If nothing else is on the row, it is a comment line.
            if info.kind == 'blank':
                # Label it a comment.
                info.kind = 'comment'
            # Otherwise the row holds code first, so the comment is a trailing comment.
            else:
                # Record the trailing comment.
                info.trail = True
            # Next token.
            continue
        # Layout-only tokens (newlines inside brackets, indents, dedents, end of file) carry no code.
        if kind in (tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
            # Next token: these tokens carry no code of their own.
            continue
        # A NEWLINE token ends a logical statement (NL, used inside brackets, does not).
        if kind == tokenize.NEWLINE:
            # The next token starts a new statement.
            at_start = True
            # Next token.
            continue
        # The Line for the token's first row.
        info = result[srow - 1]
        # Only the first token on a row sets the row's kind and text.
        if srow not in seen:
            # Remember that this row has been handled.
            seen.add(srow)
            # The row holds code.
            info.kind = 'code'
            # A row is a continuation when the previous statement was not finished before this token.
            info.cont = not at_start
            # Keep the line's text (the slices together equal the whole line).
            info.code = lines[srow - 1][:scol] + lines[srow - 1][scol:]
        # Any further token belongs to the same statement.
        at_start = False
        # Operator tokens include the brackets.
        if kind == tokenize.OP:
            # A comparison gives True or False, which add as 1 or 0: an opening bracket deepens by one.
            depth += string in '([{'
            # A closing bracket makes the depth shallower by one.
            depth -= string in ')]}'
        # Rows after the first of a multi-line token (a triple-quoted string)...
        for row in range(srow + 1, erow + 1):
            # Rows after the first of a multi-line token (a triple-quoted string) are string text, not code.
            result[row - 1].kind = 'string'
            # Mark them as handled.
            seen.add(row)
    # Strip trailing comments from the code text, and mark docstring statements as not-doing strings.
    # Strip trailing comments from the code text, and mark docstring statements as not-doing strings.
    # Walk the rows with their 1-based numbers, matching the docstring table.
    for number, info in enumerate(result, 1):
        # For code rows...
        if info.kind == 'code':
            # ...trim surrounding whitespace.
            info.code = info.code.strip()
        # A docstring statement begins on this row.
        if number in docs:
            # The row is string text, not code.
            info.kind = 'string'
            # Every row of a multi-line docstring is string text as well.
            for row in range(number, docs[number] + 1):
                # Label the row.
                result[row - 1].kind = 'string'
    # Return the classified lines and the syntax tree (measure needs the tree to find functions).
    return result, tree


# Section: measures, which turn the classified lines into counts.
# ---------------------------------------------------------------- measures

# Decide whether the file has a header: the copyright line plus a purpose sentence of four or more words in a comment or docstring.
# Input: the file's lines. Output: True or False.
def has_header(lines_text):
    """True when the first 25 lines hold the copyright text and a purpose sentence."""
    # Only the first 25 lines are searched for a header.
    head = lines_text[:HEADER_LINES]
    # Join them into one text so the copyright pattern can search it in one go.
    joined = '\n'.join(head)
    # Without the exact copyright line there is no header.
    if not COPYRIGHT.search(joined):
        # Report no header.
        return False
    # Look for a purpose sentence.
    for line in head:
        # Trim the line.
        body = line.strip()
        # Skip the shebang, the coding line and the copyright line; they are not the purpose sentence.
        if body.startswith('#!') or 'coding' in body[:20] or COPYRIGHT.search(body):
            # Go to the next line.
            continue
        # Remove the comment or docstring markers, leaving only the words.
        body = re.sub(r'^(?:#+|//+/?|/\*+|\*+|"""|r""")\s*', '', body).strip(' */"')
        # Four or more words on a comment or docstring line count as the sentence saying what the file is for.
        if len(body.split()) >= 4 and (line.strip()[:1] in '#/*"' or line.strip().startswith('"""')):
            # Header found.
            return True
    # No purpose sentence: no header.
    return False


# Check that a declaration has a comment block directly above, skipping decorator or attribute lines.
# Input: the classified lines, the declaration's index and whether the language is Swift. Output: True or False. In Swift only /// or /** */ lines count.
def comment_above(lines, index, swift):
    """True when the line above `index`, after skipping decorator and attribute lines, is a (doc) comment line."""
    # Start with the line above the declaration.
    index -= 1
    # Skip decorator and attribute lines (code lines starting with @).
    while index >= 0 and lines[index].kind == 'code' and lines[index].code.startswith('@'):
        # Skip upward over decorator or attribute lines, which sit between the comment and the declaration.
        index -= 1
    # Nothing above, or the line above is not a comment.
    if index < 0 or lines[index].kind != 'comment':
        # No block comment.
        return False
    # Swift needs a doc comment; other languages accept any comment.
    return lines[index].doc if swift else True


# Measure one file. Input: path and language. Output: dict with the header result and the counts of declarations, documented declarations, doing lines and covered lines; None when the file cannot be read as its language.
def measure(path, language):
    """Return a dict of counts for one file, or None when it cannot be read as its language."""
    # Read as UTF-8; undecodable bytes become a replacement character rather than an error.
    with open(path, encoding='utf-8', errors='replace') as handle:
        # The whole file as text.
        text = handle.read()
    # The lines again, for the header test.
    raw_lines = text.split('\n')
    # Line indexes of declarations that need a block comment.
    decls = set()
    # Line indexes of Python declarations that have a docstring.
    docstring_decls = set()
    # Scan inside try: a file that is not valid Python or text is reported as unreadable instead of stopping the run.
    try:
        # Python is read with tokenize and ast.
        if language == 'python':
            # Classify the lines and get the syntax tree.
            lines, tree = scan_python(text)
            # Walk the tree to find functions and classes.
            for node in ast.walk(tree):
                # Any function, async function or class counts as a declaration.
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    # Record its line (0-based, matching the list of lines).
                    decls.add(node.lineno - 1)
                    # A docstring counts as the declaration's block comment.
                    if ast.get_docstring(node, clean=False) is not None:
                        # Record that it has one.
                        docstring_decls.add(node.lineno - 1)
        # Shell scripts.
        elif language == 'shell':
            # Classify the lines.
            lines = scan_shell(text)
        # C and Swift share one scanner.
        else:
            # Classify, telling the scanner whether the text is Swift.
            lines = scan_c_like(text, language == 'swift')
    # A file that cannot be parsed is reported as unreadable, not counted.
    except (SyntaxError, tokenize.TokenError, IndentationError):
        # Report 'cannot read' to the caller.
        return None
    # Swift declarations are found with the regular expressions above.
    if language == 'swift':
        # Walk the lines with their numbers.
        for number, info in enumerate(lines):
            # Real statement starts only (not continuations) that match a declaration pattern.
            if info.kind == 'code' and not info.cont and (SWIFT_DECL.match(info.code) or SWIFT_BODY_VAR.match(info.code)):
                # Record the declaration.
                decls.add(number)
    # Shell functions.
    elif language == 'shell':
        # Walk the lines with their numbers.
        for number, info in enumerate(lines):
            # A statement start that looks like a function head.
            if info.kind == 'code' and not info.cont and SHELL_FUNC.match(info.code):
                # Record the declaration.
                decls.add(number)
    # C functions.
    elif language == 'c':
        # Walk the lines with their numbers.
        for number, info in enumerate(lines):
            # Top-level code lines (brace depth 0) that are not directives or typedefs, ...
            if (info.kind == 'code' and not info.cont and info.brace == 0 and not info.code.startswith(('#', 'typedef'))
                    # ...do not have '=' before the bracket (not a variable) and look like a function head ...
                    and '=' not in info.code.split('(')[0] and C_FUNC.match(info.code)
                    # ...and the line does not end with ';' (a prototype, not a definition).
                    and not info.code.rstrip().endswith(';')):
                # Record the declaration.
                decls.add(number)
    # Count declarations that have a docstring or a block comment above (C also accepts a comment on the previous line).
    doc_hits = sum(1 for number in decls
                   if number in docstring_decls or comment_above(lines, number, language == 'swift')
                   or (language == 'c' and number > 0 and lines[number - 1].kind == 'comment'))
    # Counters for lines that do something and lines with a comment.
    doing = covered = 0
    # The header lines are skipped when counting code lines.
    start = header_end(raw_lines)
    # Walk every line with its index.
    for number, info in enumerate(lines):
        # Skip anything that is not the start of a code statement, or is a declaration (already counted), or is in the header.
        if info.kind != 'code' or info.cont or number in decls or number < start:
            # Next line: this one is not a counted statement start.
            continue
        # Skip lines that never need a comment (lone closers, else and so on) and empty ones.
        if any(pattern.match(info.code) for pattern in NON_DOING) or not info.code:
            # Next line: this one never needs a comment.
            continue
        # This line needs a comment.
        doing += 1
        # A comment line directly above covers the line, except a Swift doc comment, which belongs to the declaration.
        above = number > start and lines[number - 1].kind == 'comment' and not (language == 'swift' and lines[number - 1].doc)
        # A trailing comment or a comment above covers it.
        if info.trail or above:
            # Count it as covered.
            covered += 1
    # Return the counts and the header result in one dict.
    return {'header': has_header(raw_lines), 'decls': len(decls), 'docs': doc_hits, 'doing': doing, 'covered': covered}


# Count how many top lines belong to the header (blank lines and comment lines), so they are not treated as code.
def header_end(raw_lines):
    """Number of leading lines taken up by the header (shebang and comment lines) so they are not counted as code."""
    # Count of header lines.
    count = 0
    # Look at the first 25 lines.
    for line in raw_lines[:HEADER_LINES]:
        # Blank lines and lines starting a comment belong to the header.
        if line.strip() == '' or line.lstrip().startswith(('#', '//', '/*', '*', '"""')):
            # One more header line.
            count += 1
        # The first code line ends the header.
        else:
            # Stop counting.
            break
    # Return the count.
    return count


# Section: finding the files and printing the report.
# ---------------------------------------------------------------- driver

# Find the source files under the given paths. Input: a list of files or folders and the repository root. Output: a sorted, de-duplicated list of (path relative to the root, language). Missing paths are skipped.
def gather(paths, root):
    """Return a sorted list of (relative path, language) for every readable source file under the given paths."""
    # The (path, language) pairs found.
    found = []
    # Handle each path given on the command line.
    for item in paths:
        # Absolute paths are used as they are; others are relative to the repository root.
        full = item if os.path.isabs(item) else os.path.join(root, item)
        # A single file...
        if os.path.isfile(full):
            # ...is the only candidate.
            candidates = [full]
        # A folder...
        elif os.path.isdir(full):
            # ...starts with no candidates and is walked.
            candidates = []
            # os.walk visits every sub-folder.
            for folder, names, files in os.walk(full):
                # Edit the folder list in place (names[:] =) so os.walk skips the folders in SKIP_DIRS.
                names[:] = sorted(name for name in names if name not in SKIP_DIRS)
                # Add every file in this folder, sorted so the output is stable.
                candidates.extend(os.path.join(folder, name) for name in sorted(files))
        # A path that is neither a file nor a folder.
        else:
            # Skip it without error.
            continue
        # Check each candidate.
        for candidate in candidates:
            # Look up the language from the file extension; unknown extensions give None.
            language = EXTENSIONS.get(os.path.splitext(candidate)[1].lower())
            # Only known source types are kept.
            if language:
                # Keep the path relative to the repository root, as the report prints it.
                found.append((os.path.relpath(candidate, root), language))
    # set() removes duplicates (a file named twice) and sorted() orders the result.
    return sorted(set(found))


# Percentage of part in whole; an empty whole counts as 100 so empty files are never 'worst'.
def percent(part, whole):
    """Percentage of part in whole; an empty whole counts as 100 so empty files are never 'worst'."""
    # A conditional expression guards against dividing by zero.
    return 100.0 if whole == 0 else 100.0 * part / whole


# Entry point. Input: the command-line arguments. Output: the exit status, 0 normally, 1 when --min-line-coverage is given and a file falls below it. Prints the report to the terminal; writes no files.
def main(argv):
    """Measure the files, print the report and return the exit status."""
    # The repository root: two folders up from tools/audit-checks.
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
    # Create the command-line parser.
    parser = argparse.ArgumentParser(description='Report B1 comment coverage.')
    # --paths takes any number of files or folders; the default is the source folders and the two scripts.
    parser.add_argument('--paths', nargs='*', default=['src', 'tools', 'BuildApp.command', 'Launch.command'])
    # The minimum line-coverage percentage; also spelled --fail-under; dest names the variable that stores it.
    parser.add_argument('--min-line-coverage', '--fail-under', dest='minimum', type=float, default=None)
    # --worst sets how many files the 'worst' table lists.
    parser.add_argument('--worst', type=int, default=20)
    # --all lists every file instead; store_true makes it a flag with no value.
    parser.add_argument('--all', action='store_true', help='list every file, not only the worst')
    # Read the arguments, skipping the program name at position 0.
    args = parser.parse_args(argv[1:])
    # One result row per measured file.
    rows = []
    # Files that could not be parsed.
    unreadable = []
    # For each file found under the paths.
    for relative, language in gather(args.paths, root):
        # Measure it; None means it could not be read.
        counts = measure(os.path.join(root, relative), language)
        # An unreadable file...
        if counts is None:
            # ...is listed at the end...
            unreadable.append(relative)
            # ...and left out of the totals.
            continue
        # Add the path and language to the counts.
        counts.update(path=relative, language=language)
        # Keep the row.
        rows.append(counts)
    # Print the first line of the report.
    print('Comment coverage (standard B1), %d file(s)' % len(rows))
    # Print the column headings of the summary table.
    print('%-8s %6s %14s %14s %20s' % ('language', 'files', 'header', 'doc comments', 'line comments'))
    # The languages present, in alphabetical order.
    groups = sorted({row['language'] for row in rows})
    # One summary line per language, then one for 'all'.
    for name in groups + ['all']:
        # The rows to add up: every row for 'all', or those in this language.
        part = [row for row in rows if name == 'all' or row['language'] == name]
        # How many of these files have a header.
        headers = sum(row['header'] for row in part)
        # Total declarations and how many of them carry a block comment.
        decls, docs = sum(row['decls'] for row in part), sum(row['docs'] for row in part)
        # Total statement lines and how many of them are covered.
        doing, covered = sum(row['doing'] for row in part), sum(row['covered'] for row in part)
        # Print the summary line with counts and percentages; an empty declaration list counts as 100 percent.
        print('%-8s %6d %5d (%5.1f%%) %5d (%5.1f%%) %7d/%-6d (%5.1f%%)' % (
            name, len(part), headers, percent(headers, len(part)), docs, percent(docs, decls) if decls else 100.0,
            covered, doing, percent(covered, doing)))
        # Also print the declaration counts under each language, but not under 'all'.
        if name != 'all':
            # Print them.
            print('%-8s %6s %14s %14s' % ('', '', '', '(%d of %d declarations)' % (docs, decls)))
    # Order the rows with the lowest line coverage first; ties go to the file with the most uncovered lines.
    ordered = sorted(rows, key=lambda row: (percent(row['covered'], row['doing']), -(row['doing'] - row['covered'])))
    # Show every row with --all, otherwise only the worst few that have lines to count.
    shown = ordered if args.all else [row for row in ordered if row['doing'] > 0][:args.worst]
    # Print the heading of the second table.
    print('\n%s files by line coverage' % ('All' if args.all else 'Worst %d' % len(shown)))
    # Print its column headings.
    print('%-52s %-6s %-6s %-9s %s' % ('file', 'lang', 'header', 'docs', 'lines'))
    # One line per file shown.
    for row in shown:
        # Print the file's counts; the path is cut to its last 52 characters so the columns line up.
        print('%-52s %-6s %-6s %3d/%-5d %4d/%-5d %5.1f%%' % (
            row['path'][-52:], row['language'], 'yes' if row['header'] else 'NO', row['docs'], row['decls'],
            row['covered'], row['doing'], percent(row['covered'], row['doing'])))
    # List the files that could not be read.
    for relative in unreadable:
        # Say so, so a parse error is not mistaken for full coverage.
        print('UNREADABLE (not counted): %s' % relative)
    # Remind the reader that this is a heuristic.
    print('\nThis is a heuristic (see the file header for its limits). It checks that comments exist, not that they are good.')
    # Only when a minimum percentage was given.
    if args.minimum is not None:
        # Find the files below the minimum.
        low = [row for row in rows if percent(row['covered'], row['doing']) < args.minimum]
        # Any file below it is a failure.
        if low:
            # Say so.
            print('FAIL: %d file(s) below %.1f%% line coverage' % (len(low), args.minimum))
            # Exit status 1 tells scripts the check failed.
            return 1
        # Say that every file passed.
        print('OK: every file is at or above %.1f%% line coverage' % args.minimum)
    # Exit status 0: success (also the result when no minimum is given).
    return 0


# Run main() only when the file is executed, not when it is imported.
if __name__ == '__main__':
    # sys.exit passes main's return value to the shell as the exit status.
    sys.exit(main(sys.argv))
