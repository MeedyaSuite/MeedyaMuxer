#!/usr/bin/env python3
# Check that a bundled MKVToolNix program does not import Qt JSON, CBOR, XML or DOM reader code (D-118).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fail if a bundled MKVToolNix program imports Qt's JSON, CBOR, XML or DOM reader code (D-118).

Path: tools/audit-checks/check_mkvtoolnix_qt_imports.py

Usage: check_mkvtoolnix_qt_imports.py PROGRAM [PROGRAM ...]

The bundled Qt Core may be a release behind a Qt security fix. The faults named in
docs/plans/security-scan-report.md are all in Qt's JSON, CBOR and XML readers. MKVToolNix reads XML with
pugixml and JSON with nlohmann-json, so its programs should never import those Qt classes. This reads each
program's undefined symbols (`nm -u`), turns them into readable names (`c++filt`) and stops if any name
belongs to one of those classes. It runs no program it is given.
"""
# How this file fits: a build/audit check run on the programs (mkvmerge, mkvextract and so on) copied into the app, so
# that a Qt security fault in the bundled Qt Core (the JSON, CBOR and XML readers named in
# docs/plans/security-scan-report.md, decision D-118) cannot be reached by a hostile media file. It exits 0 when every
# program given is clean, 1 when any imports a forbidden Qt symbol or cannot be read, 2 for a missing argument.
# Tools used: /usr/bin/nm lists a program's symbols; -u keeps the undefined ones, which are what the program imports from
# shared libraries. /usr/bin/c++filt turns mangled C++ names back into readable ones.
# subprocess runs them: https://docs.python.org/3/library/subprocess.html ; re matches the names; sys gives arguments and stderr.
import re
# subprocess: runs nm and c++filt.
import subprocess
# sys: command-line arguments and standard error.
import sys

# A name is forbidden when it starts a Qt class called QJson..., QCbor..., QXml..., QDom... or QBinaryJson... The (?<![A-Za-z])
# look-behind stops a match in the middle of a longer word, but allows a digit before the Q, because a mangled C++ name
# carries its length as digits (for example 9QJsonDocument). \w* takes the rest of the symbol name so the whole name is reported.
FORBIDDEN = re.compile(r'(?<![A-Za-z])Q(?:Json|Cbor|Xml|Dom|BinaryJson)\w*')


# The most seconds nm or c++filt may take for one program before the check fails instead of waiting.
TOOL_SECONDS = 60


# List the forbidden Qt symbols a program imports. Input: path to a program. Output: sorted list of unique readable
# symbol lines (empty when none). Raises ValueError when nm or c++filt fails (for example, the file is not a program).
# Side effects: starts two system programs; the program itself is never run.
def imported_qt_readers(path):
    """The readable names of the forbidden Qt symbols that the program imports (empty when none)."""
    # Run nm -u on the file and capture its text output.
    # No standard input and a time limit, so a stuck tool can never hang the caller (it did, once, when started from Python).
    try:
        nm = subprocess.run(('/usr/bin/nm', '-u', path), capture_output=True, text=True, stdin=subprocess.DEVNULL,
                            timeout=TOOL_SECONDS)
    # nm took too long.
    except subprocess.TimeoutExpired:
        # Same kind of failure as any other nm problem.
        raise ValueError(f'nm took longer than {TOOL_SECONDS} seconds on {path}')
    # A non-zero exit means nm could not read the file (not an object file, missing, no permission).
    if nm.returncode != 0:
        # Report the first 200 characters of nm's complaint.
        raise ValueError(f'nm could not read {path}: {nm.stderr.strip()[:200]}')
    # Feed nm's output to c++filt on its standard input to get readable names.
    try:
        filt = subprocess.run(('/usr/bin/c++filt',), input=nm.stdout, capture_output=True, text=True, timeout=TOOL_SECONDS)
    # c++filt took too long.
    except subprocess.TimeoutExpired:
        # Fail instead of waiting for ever.
        raise ValueError(f'c++filt took longer than {TOOL_SECONDS} seconds')
    # c++filt itself failing is also an error.
    if filt.returncode != 0:
        # Raise with a short fixed message.
        raise ValueError('c++filt failed')
    # The readable and the raw names are both searched, so a name c++filt cannot read still counts.
    # Set comprehension over the readable lines plus the raw lines, keeping those the pattern finds; sorted() makes the result list stable.
    return sorted({line.strip() for line in filt.stdout.splitlines() + nm.stdout.splitlines()
                   if FORBIDDEN.search(line)})


# Check each program named on the command line. Input: list of paths. Output: exit status (0 all clean, 1 at least one failed, 2 no arguments). Prints OK or FAIL lines (FAIL to standard error).
def main(paths):
    # No programs given: nothing to check, which is a usage error.
    if not paths:
        # Print the usage line to standard error.
        print('usage: check_mkvtoolnix_qt_imports.py PROGRAM [PROGRAM ...]', file=sys.stderr)
        # Exit status 2 means wrong usage.
        return 2
    # Count of programs that failed.
    bad = 0
    # Check every program, not just until the first failure, so one run shows all faults.
    for path in paths:
        # A try so one unreadable file does not stop the others.
        try:
            # The forbidden names this program imports.
            found = imported_qt_readers(path)
        # nm or c++filt failed for this file.
        except ValueError as error:
            # Show why; the program counts as failed.
            print(f'FAIL: {error}', file=sys.stderr)
            # Count the failure.
            bad += 1
            # Go on to the next program.
            continue
        # At least one forbidden import.
        if found:
            # Count the failure.
            bad += 1
            # Show the file and up to five of the names found.
            print(f'FAIL: {path} imports Qt reader code that must not be reachable: ' + '; '.join(found[:5]),
                  file=sys.stderr)
        else:
            # Say it is clean.
            print(f'OK: {path} imports no Qt JSON, CBOR, XML or DOM symbols')
    # Return 1 if anything failed, else 0.
    return 1 if bad else 0


# Run main when started as a program (not when imported), and pass its result to sys.exit as the exit status.
if __name__ == '__main__':
    # Skip the program name in sys.argv; the rest are the programs to check.
    sys.exit(main(sys.argv[1:]))
