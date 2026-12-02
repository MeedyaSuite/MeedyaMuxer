#!/usr/bin/env python3
"""Fail if a bundled MKVToolNix program imports Qt's JSON, CBOR, XML or DOM reader code (D-118).

Path: tools/audit-checks/check_mkvtoolnix_qt_imports.py

Usage: check_mkvtoolnix_qt_imports.py PROGRAM [PROGRAM ...]

The bundled Qt Core may be a release behind a Qt security fix. The faults named in
docs/plans/security-scan-report.md are all in Qt's JSON, CBOR and XML readers. MKVToolNix reads XML with
pugixml and JSON with nlohmann-json, so its programs should never import those Qt classes. This reads each
program's undefined symbols (`nm -u`), turns them into readable names (`c++filt`) and stops if any name
belongs to one of those classes. It runs no program it is given.
"""
import re
import subprocess
import sys

FORBIDDEN = re.compile(r'(?<![A-Za-z])Q(?:Json|Cbor|Xml|Dom|BinaryJson)\w*')


def imported_qt_readers(path):
    """The readable names of the forbidden Qt symbols that the program imports (empty when none)."""
    nm = subprocess.run(('/usr/bin/nm', '-u', path), capture_output=True, text=True)
    if nm.returncode != 0:
        raise ValueError(f'nm could not read {path}: {nm.stderr.strip()[:200]}')
    filt = subprocess.run(('/usr/bin/c++filt',), input=nm.stdout, capture_output=True, text=True)
    if filt.returncode != 0:
        raise ValueError('c++filt failed')
    # The readable and the raw names are both searched, so a name c++filt cannot read still counts.
    return sorted({line.strip() for line in filt.stdout.splitlines() + nm.stdout.splitlines()
                   if FORBIDDEN.search(line)})


def main(paths):
    if not paths:
        print('usage: check_mkvtoolnix_qt_imports.py PROGRAM [PROGRAM ...]', file=sys.stderr)
        return 2
    bad = 0
    for path in paths:
        try:
            found = imported_qt_readers(path)
        except ValueError as error:
            print(f'FAIL: {error}', file=sys.stderr)
            bad += 1
            continue
        if found:
            bad += 1
            print(f'FAIL: {path} imports Qt reader code that must not be reachable: ' + '; '.join(found[:5]),
                  file=sys.stderr)
        else:
            print(f'OK: {path} imports no Qt JSON, CBOR, XML or DOM symbols')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
