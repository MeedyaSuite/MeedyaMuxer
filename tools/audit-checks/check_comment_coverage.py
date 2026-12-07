#!/usr/bin/env python3
# Report how much of the code carries comments as standard B1 asks: file header, block comments, line comments.
# Copyright © 2026 MWBM Partners. All rights reserved.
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
import argparse
import ast
import io
import os
import re
import sys
import tokenize

EXTENSIONS = {'.py': 'python', '.swift': 'swift', '.zsh': 'shell', '.command': 'shell', '.c': 'c', '.h': 'c'}
SKIP_DIRS = {'.git', '__pycache__', 'build', 'node_modules', 'third_party'}
HEADER_LINES = 25
COPYRIGHT = re.compile(r'Copyright © (\d{4}(?:[–-]\d{4})?) MWBM Partners\. All rights reserved\.')
NON_DOING = [
    re.compile(r'^[\]\)\}]+[,;:)]*$'),
    re.compile(r'^(?:\}\s*)?else\s*[:{]?$'),
    re.compile(r'^(?:try|finally|do|then)\s*[:{]?$'),
    re.compile(r'^(?:fi|done|esac|;;|\{|\}|\))$'),
    re.compile(r'^@[\w.]+(?:\(.*\))?$'),
]
MODIFIERS = (r'(?:(?:public|private|fileprivate|internal|open|final|static|class|override|mutating|nonmutating|nonisolated|'
             r'convenience|required|indirect|lazy|dynamic|weak|unowned|prefix|postfix|infix)(?:\([^)]*\))?\s+)*')
SWIFT_DECL = re.compile(r'^(?:@[\w.]+(?:\([^)]*\))?\s+)*' + MODIFIERS +
                        r'(?:func|init|deinit|subscript|class|struct|enum|protocol|extension|actor)\b')
SWIFT_BODY_VAR = re.compile(r'^(?:@[\w.]+(?:\([^)]*\))?\s+)*' + MODIFIERS + r'var\s+\w+\s*:[^={]*\{\s*$')
SHELL_FUNC = re.compile(r'^(?:function\s+[\w:.-]+|[\w:.-]+\s*\(\s*\))')
C_FUNC = re.compile(r'^[A-Za-z_][\w\s\*]*?\b[A-Za-z_]\w*\s*\([^;]*$')


class Line:
    """What one physical line is: kind is blank, comment, code or string; trail says a comment ends a code line."""

    def __init__(self, kind='blank', trail=False, cont=False, code='', doc=False):
        """Store the classification of the line."""
        self.kind, self.trail, self.cont, self.code, self.doc = kind, trail, cont, code, doc


# ---------------------------------------------------------------- scanners

def scan_c_like(text, swift):
    """Classify each line of Swift or C text; also record brace depth at the start of each line in `.brace`."""
    lines = text.split('\n')
    result = [Line() for _ in lines]
    for line in result:
        line.brace = 0
    stack = []  # frames: ('string', hashes, multi) or ('interp', depth)
    block = 0  # block comment nesting depth
    block_doc = False
    brace = paren = 0
    for number, raw in enumerate(lines):
        info = result[number]
        info.brace = brace
        info.cont = paren > 0
        in_string_at_start = bool(stack) and stack[-1][0] == 'string'
        in_block_at_start = block > 0
        has_code = has_comment = False
        code = []
        if in_block_at_start:
            has_comment = True
            info.doc = block_doc
        i, size = 0, len(raw)
        while i < size:
            ch = raw[i]
            if block > 0:
                has_comment = True
                if swift and raw.startswith('/*', i):
                    block += 1
                    i += 2
                elif raw.startswith('*/', i):
                    block -= 1
                    i += 2
                else:
                    i += 1
                continue
            if stack and stack[-1][0] == 'string':
                _, hashes, multi = stack[-1]
                quote = '"""' if multi else '"'
                if raw.startswith(quote + '#' * hashes, i):
                    stack.pop()
                    i += len(quote) + hashes
                    code.append('S')
                elif ch == '\\' and raw.startswith('#' * hashes + '(', i + 1):
                    stack.append(('interp', 0))
                    i += 2 + hashes
                elif ch == '\\':
                    i += 2
                else:
                    i += 1
                continue
            if ch.isspace():
                if code and code[-1] != ' ':
                    code.append(' ')
                i += 1
                continue
            if raw.startswith('//', i):
                has_comment = True
                if not has_code and (raw.startswith('///', i) and not raw.startswith('////', i)):
                    info.doc = True
                break
            if raw.startswith('/*', i):
                block = 1
                has_comment = True
                if not has_code and raw.startswith('/**', i) and not raw.startswith('/**/', i):
                    block_doc = True
                    info.doc = True
                elif not has_code:
                    block_doc = False
                i += 2
                continue
            has_code = True
            if swift and (ch == '"' or ch == '#'):
                hashes = 0
                while raw.startswith('#', i + hashes):
                    hashes += 1
                j = i + hashes
                if j < size and raw[j] == '"':
                    multi = raw.startswith('"""', j)
                    stack.append(('string', hashes, multi))
                    i = j + (3 if multi else 1)
                    continue
            elif not swift and ch in '"\'':
                j = i + 1
                while j < size and raw[j] != ch:
                    j += 2 if raw[j] == '\\' else 1
                i = j + 1
                code.append('S')
                continue
            if stack and stack[-1][0] == 'interp':
                if ch == '(':
                    stack[-1] = ('interp', stack[-1][1] + 1)
                elif ch == ')':
                    if stack[-1][1] == 0:
                        stack.pop()
                        i += 1
                        continue
                    stack[-1] = ('interp', stack[-1][1] - 1)
            if ch in '([':
                paren += 1
            elif ch in ')]':
                paren = max(0, paren - 1)
            elif ch == '{':
                brace += 1
            elif ch == '}':
                brace = max(0, brace - 1)
            code.append(ch)
            i += 1
            # An unterminated single-line string cannot continue to the next line.
            if stack and stack[-1][0] == 'string' and not stack[-1][2] and i >= size:
                stack.pop()
        if in_string_at_start and not has_code:
            info.kind = 'string'
        elif has_code or (stack and stack[-1][0] == 'string' and not has_comment and not in_string_at_start):
            info.kind = 'code'
            info.trail = has_comment
            info.code = ''.join(code).strip()
            info.doc = False
        elif has_comment:
            info.kind = 'comment'
        else:
            info.kind = 'blank' if not in_string_at_start else 'string'
    return result


def scan_shell(text):
    """Classify each line of shell text; here-document bodies, multi-line quotes and continuations are 'string'."""
    lines = text.split('\n')
    result = []
    quote = None
    heredocs = []
    continued = False
    for raw in lines:
        info = Line()
        result.append(info)
        if heredocs:
            info.kind = 'string'
            if raw.strip() == heredocs[0]:
                heredocs.pop(0)
            continue
        info.cont = continued
        guarded = quote is not None
        continued = False
        stripped = raw.strip()
        if not guarded and stripped == '':
            continue
        if not guarded and stripped.startswith('#') and not info.cont:
            info.kind = 'comment'
            continue
        info.kind = 'string' if guarded else 'code'
        i, size = 0, len(raw)
        end = size
        while i < size:
            ch = raw[i]
            if quote is None:
                if ch == '\\':
                    if i + 1 == size:
                        continued = True
                    i += 2
                    continue
                if ch == '#' and (i == 0 or raw[i - 1] in ' \t;|&('):
                    info.trail = True
                    end = i
                    break
                if ch in '\'"':
                    quote = ch
                elif raw.startswith('<<<', i):
                    i += 3
                    continue
                elif raw.startswith('<<', i):
                    found = re.match(r'<<-?[ \t]*(?:\\?(\w+)|\'([^\']+)\'|"([^"]+)")', raw[i:])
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
        if info.kind == 'code':
            info.code = raw[:end].strip()
    return result


def scan_python(text):
    """Classify each line of Python text with tokenize; also return the line numbers of docstring statements."""
    lines = text.split('\n')
    result = [Line() for _ in lines]
    tree = ast.parse(text)
    docs = {}
    for node in ast.walk(tree):
        for stmt in getattr(node, 'body', []) if isinstance(getattr(node, 'body', None), list) else []:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                docs[stmt.lineno] = stmt.end_lineno
    at_start = True
    depth = 0
    seen = set()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        kind, string, (srow, scol), (erow, _), _ = tok
        if kind == tokenize.COMMENT:
            info = result[srow - 1]
            if info.kind == 'blank':
                info.kind = 'comment'
            else:
                info.trail = True
            continue
        if kind in (tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
            continue
        if kind == tokenize.NEWLINE:
            at_start = True
            continue
        info = result[srow - 1]
        if srow not in seen:
            seen.add(srow)
            info.kind = 'code'
            info.cont = not at_start
            info.code = lines[srow - 1][:scol] + lines[srow - 1][scol:]
        at_start = False
        if kind == tokenize.OP:
            depth += string in '([{'
            depth -= string in ')]}'
        for row in range(srow + 1, erow + 1):
            result[row - 1].kind = 'string'
            seen.add(row)
    # Strip trailing comments from the code text, and mark docstring statements as not-doing strings.
    for number, info in enumerate(result, 1):
        if info.kind == 'code':
            info.code = info.code.strip()
        if number in docs:
            info.kind = 'string'
            for row in range(number, docs[number] + 1):
                result[row - 1].kind = 'string'
    return result, tree


# ---------------------------------------------------------------- measures

def has_header(lines_text):
    """True when the first 25 lines hold the copyright text and a purpose sentence."""
    head = lines_text[:HEADER_LINES]
    joined = '\n'.join(head)
    if not COPYRIGHT.search(joined):
        return False
    for line in head:
        body = line.strip()
        if body.startswith('#!') or 'coding' in body[:20] or COPYRIGHT.search(body):
            continue
        body = re.sub(r'^(?:#+|//+/?|/\*+|\*+|"""|r""")\s*', '', body).strip(' */"')
        if len(body.split()) >= 4 and (line.strip()[:1] in '#/*"' or line.strip().startswith('"""')):
            return True
    return False


def comment_above(lines, index, swift):
    """True when the line above `index`, after skipping decorator and attribute lines, is a (doc) comment line."""
    index -= 1
    while index >= 0 and lines[index].kind == 'code' and lines[index].code.startswith('@'):
        index -= 1
    if index < 0 or lines[index].kind != 'comment':
        return False
    return lines[index].doc if swift else True


def measure(path, language):
    """Return a dict of counts for one file, or None when it cannot be read as its language."""
    with open(path, encoding='utf-8', errors='replace') as handle:
        text = handle.read()
    raw_lines = text.split('\n')
    decls = set()
    docstring_decls = set()
    try:
        if language == 'python':
            lines, tree = scan_python(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    decls.add(node.lineno - 1)
                    if ast.get_docstring(node, clean=False) is not None:
                        docstring_decls.add(node.lineno - 1)
        elif language == 'shell':
            lines = scan_shell(text)
        else:
            lines = scan_c_like(text, language == 'swift')
    except (SyntaxError, tokenize.TokenError, IndentationError):
        return None
    if language == 'swift':
        for number, info in enumerate(lines):
            if info.kind == 'code' and not info.cont and (SWIFT_DECL.match(info.code) or SWIFT_BODY_VAR.match(info.code)):
                decls.add(number)
    elif language == 'shell':
        for number, info in enumerate(lines):
            if info.kind == 'code' and not info.cont and SHELL_FUNC.match(info.code):
                decls.add(number)
    elif language == 'c':
        for number, info in enumerate(lines):
            if (info.kind == 'code' and not info.cont and info.brace == 0 and not info.code.startswith(('#', 'typedef'))
                    and '=' not in info.code.split('(')[0] and C_FUNC.match(info.code)
                    and not info.code.rstrip().endswith(';')):
                decls.add(number)
    doc_hits = sum(1 for number in decls
                   if number in docstring_decls or comment_above(lines, number, language == 'swift')
                   or (language == 'c' and number > 0 and lines[number - 1].kind == 'comment'))
    doing = covered = 0
    start = header_end(raw_lines)
    for number, info in enumerate(lines):
        if info.kind != 'code' or info.cont or number in decls or number < start:
            continue
        if any(pattern.match(info.code) for pattern in NON_DOING) or not info.code:
            continue
        doing += 1
        above = number > start and lines[number - 1].kind == 'comment' and not (language == 'swift' and lines[number - 1].doc)
        if info.trail or above:
            covered += 1
    return {'header': has_header(raw_lines), 'decls': len(decls), 'docs': doc_hits, 'doing': doing, 'covered': covered}


def header_end(raw_lines):
    """Number of leading lines taken up by the header (shebang and comment lines) so they are not counted as code."""
    count = 0
    for line in raw_lines[:HEADER_LINES]:
        if line.strip() == '' or line.lstrip().startswith(('#', '//', '/*', '*', '"""')):
            count += 1
        else:
            break
    return count


# ---------------------------------------------------------------- driver

def gather(paths, root):
    """Return a sorted list of (relative path, language) for every readable source file under the given paths."""
    found = []
    for item in paths:
        full = item if os.path.isabs(item) else os.path.join(root, item)
        if os.path.isfile(full):
            candidates = [full]
        elif os.path.isdir(full):
            candidates = []
            for folder, names, files in os.walk(full):
                names[:] = sorted(name for name in names if name not in SKIP_DIRS)
                candidates.extend(os.path.join(folder, name) for name in sorted(files))
        else:
            continue
        for candidate in candidates:
            language = EXTENSIONS.get(os.path.splitext(candidate)[1].lower())
            if language:
                found.append((os.path.relpath(candidate, root), language))
    return sorted(set(found))


def percent(part, whole):
    """Percentage of part in whole; an empty whole counts as 100 so empty files are never 'worst'."""
    return 100.0 if whole == 0 else 100.0 * part / whole


def main(argv):
    """Measure the files, print the report and return the exit status."""
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
    parser = argparse.ArgumentParser(description='Report B1 comment coverage.')
    parser.add_argument('--paths', nargs='*', default=['src', 'tools', 'BuildApp.command', 'Launch.command'])
    parser.add_argument('--min-line-coverage', '--fail-under', dest='minimum', type=float, default=None)
    parser.add_argument('--worst', type=int, default=20)
    parser.add_argument('--all', action='store_true', help='list every file, not only the worst')
    args = parser.parse_args(argv[1:])
    rows = []
    unreadable = []
    for relative, language in gather(args.paths, root):
        counts = measure(os.path.join(root, relative), language)
        if counts is None:
            unreadable.append(relative)
            continue
        counts.update(path=relative, language=language)
        rows.append(counts)
    print('Comment coverage (standard B1), %d file(s)' % len(rows))
    print('%-8s %6s %14s %14s %20s' % ('language', 'files', 'header', 'doc comments', 'line comments'))
    groups = sorted({row['language'] for row in rows})
    for name in groups + ['all']:
        part = [row for row in rows if name == 'all' or row['language'] == name]
        headers = sum(row['header'] for row in part)
        decls, docs = sum(row['decls'] for row in part), sum(row['docs'] for row in part)
        doing, covered = sum(row['doing'] for row in part), sum(row['covered'] for row in part)
        print('%-8s %6d %5d (%5.1f%%) %5d (%5.1f%%) %7d/%-6d (%5.1f%%)' % (
            name, len(part), headers, percent(headers, len(part)), docs, percent(docs, decls) if decls else 100.0,
            covered, doing, percent(covered, doing)))
        if name != 'all':
            print('%-8s %6s %14s %14s' % ('', '', '', '(%d of %d declarations)' % (docs, decls)))
    ordered = sorted(rows, key=lambda row: (percent(row['covered'], row['doing']), -(row['doing'] - row['covered'])))
    shown = ordered if args.all else [row for row in ordered if row['doing'] > 0][:args.worst]
    print('\n%s files by line coverage' % ('All' if args.all else 'Worst %d' % len(shown)))
    print('%-52s %-6s %-6s %-9s %s' % ('file', 'lang', 'header', 'docs', 'lines'))
    for row in shown:
        print('%-52s %-6s %-6s %3d/%-5d %4d/%-5d %5.1f%%' % (
            row['path'][-52:], row['language'], 'yes' if row['header'] else 'NO', row['docs'], row['decls'],
            row['covered'], row['doing'], percent(row['covered'], row['doing'])))
    for relative in unreadable:
        print('UNREADABLE (not counted): %s' % relative)
    print('\nThis is a heuristic (see the file header for its limits). It checks that comments exist, not that they are good.')
    if args.minimum is not None:
        low = [row for row in rows if percent(row['covered'], row['doing']) < args.minimum]
        if low:
            print('FAIL: %d file(s) below %.1f%% line coverage' % (len(low), args.minimum))
            return 1
        print('OK: every file is at or above %.1f%% line coverage' % args.minimum)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
