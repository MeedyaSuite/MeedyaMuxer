#!/usr/bin/python3
# Reads and checks third_party/tool-pins.json for tools/fetch_tools.zsh (D-422, D-423, D-426, issue 583).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pin-file checks used by the tool fetch script.

Sub-commands (the fetch script calls them; they can also be run by hand):

  list PRODUCT          print one tab-separated line per tool of that product (name, repo, tag, asset, sha256, binary,
                        install, notices folder). Exits 1, printing nothing, when ANY entry is still a placeholder or
                        malformed, or when the public product contains a Fraunhofer (FDK AAC / xHE-AAC) entry.
  scan PRODUCT PATH...  exits 1 when PRODUCT is `public` and a file (or any file under a folder, or any symbolic link) contains
                        FDK AAC marks (D-333, D-422).

The fail-closed rule: a pin that is not a real checksum is refused, so a placeholder can never be fetched by accident.
"""
# json reads the pin file; re checks the shape of values; sys gives arguments and exit codes.
import json
import os
import re
import sys
from pathlib import Path

# The pin file, found from this file's own place.
PINS = Path(__file__).resolve().parent.parent / 'third_party' / 'tool-pins.json'
# A real SHA-256: exactly 64 lower-case hexadecimal characters.
SHA = re.compile(r'[0-9a-f]{64}')
# Names that mean a Fraunhofer encoder: refused in the public product.
FDK_NAME = re.compile(r'fdk|xhe[-_]?aac|fraunhofer', re.I)
# Text that appears inside a program built with FDK AAC (the FFmpeg encoder name and its configure option).
FDK_MARKS = (b'libfdk_aac', b'libfdk-aac', b'--enable-libfdk', b'fdk-aac', b'FDK AAC', b'Fraunhofer FDK',
             # The library's own labels, found in a build that has lost the FFmpeg wrapper text (case matters).
             b'FDK Tools', b'AAC Decoder Lib', b'aacDecoder_', b'aacEncOpen')
# The two products; Plus is the private copy that is never published (D-333).
PRODUCTS = ('public', 'plus')
# The fields every entry must have, as text.
# Fields that become part of a file name or a download address: no slash, no '..', no leading '-' (it would read as an option).
PLAIN = ('name', 'asset', 'tag')
FIELDS = ('name', 'product', 'version', 'repo', 'tag', 'asset', 'sha256', 'binary', 'install', 'notices_folder')


class PinError(Exception):
    """A pin problem, with a plain sentence for the person running the build."""


def load(path=PINS):
    """The tool entries of the pin file; PinError when the file cannot be read or has the wrong shape."""
    # Read and parse; both failures become a plain error.
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise PinError(f'The pin file could not be read: {error}') from None
    # The list of tools.
    tools = data.get('tools') if isinstance(data, dict) else None
    # It must be a non-empty list of objects.
    if not isinstance(tools, list) or not tools or not all(isinstance(t, dict) for t in tools):
        raise PinError('The pin file has no list of tools.')
    # Return them.
    return tools


def check_entry(entry):
    """Raise PinError unless this entry is complete, its product is known and its checksum is real. Fraunhofer entries are
    allowed only in the Plus product."""
    # Every field present and text.
    for field in FIELDS:
        if not isinstance(entry.get(field), str) or not entry[field]:
            raise PinError(f"The pin for {entry.get('name', '?')} lacks '{field}'.")
    # Known product.
    if entry['product'] not in PRODUCTS:
        raise PinError(f"{entry['name']}: the product must be 'public' or 'plus'.")
    # The public app never carries a Fraunhofer encoder, by name or by where it comes from.
    if entry['product'] == 'public' and (FDK_NAME.search(entry['name']) or FDK_NAME.search(entry['binary'])
                                        or FDK_NAME.search(entry['asset']) or 'private' in entry['repo'].lower()):
        raise PinError(f"{entry['name']}: the public build refuses any FDK AAC or xHE-AAC program or any private-repository tool.")
    # No field may hold a tab or a line break (they would split the fetch script's list); name, asset and tag are plain names.
    for field in FIELDS:
        if '\t' in entry[field] or '\n' in entry[field] or '\r' in entry[field]:
            raise PinError(f"{entry['name']!r}: '{field}' may not hold a tab or a line break.")
    for field in PLAIN:
        if '/' in entry[field] or '..' in entry[field] or entry[field].startswith('-'):
            raise PinError(f"{entry['name']!r}: '{field}' must be a plain name (no '/', '..' or leading '-').")
    # The install place must stay inside the app and must not climb out of it.
    for field in ('install', 'binary', 'notices_folder'):
        if '..' in entry[field].split('/') or entry[field].startswith('/'):
            raise PinError(f"{entry['name']}: '{field}' must be a plain relative path.")
    # A placeholder (or any non-checksum) is refused.
    if not SHA.fullmatch(entry['sha256']) or 'PLACEHOLDER' in (entry['tag'], entry['asset'], entry['version']):
        raise PinError(f"{entry['name']}: the pin is a placeholder (no real release or checksum yet); nothing is fetched.")


def for_product(product, path=PINS):
    """The checked entries of one product. Raises PinError when any entry is refused (fail closed: a build that wants these
    tools gets all of them or none)."""
    # Unknown product names are a mistake, not an empty list.
    if product not in PRODUCTS:
        raise PinError("The product must be 'public' or 'plus'.")
    # Read the file.
    entries = load(path)
    # Only the entries of the asked product are checked; an entry of the other product is not this product's business.
    wanted = [e for e in entries if e.get('product') == product]
    # Every wanted entry must pass (check_entry also refuses an FDK entry in the public list).
    for entry in wanted:
        check_entry(entry)
    # Nothing found is also a refusal.
    if not wanted:
        raise PinError(f'No tools are pinned for {product}.')
    # Hand back the entries.
    return wanted


def has_fdk(path):
    """True when the file contains any mark of an FDK AAC build."""
    # Read in blocks, keeping the end of each block so a mark cut across two blocks is still found.
    keep = max(len(mark) for mark in FDK_MARKS) - 1
    tail = b''
    with open(path, 'rb') as handle:
        while True:
            block = handle.read(1 << 20)
            if not block:
                return False
            data = tail + block
            if any(mark in data for mark in FDK_MARKS):
                return True
            tail = data[-keep:]


def has_fdk_anywhere(path):
    """True when `path` is a file with FDK marks, a symbolic link (refused: it could point outside), or a folder holding
    either; a folder is walked completely."""
    # A link is refused outright.
    if os.path.islink(path):
        return True
    # A plain file is scanned.
    if os.path.isfile(path):
        return has_fdk(path)
    # A folder: every file and every link beneath it.
    for folder, folders, files in os.walk(path):
        for name in folders + files:
            full = os.path.join(folder, name)
            if os.path.islink(full) or (os.path.isfile(full) and has_fdk(full)):
                return True
    return False


# Text that says FDK AAC IS INCLUDED in a build (its build options or a library name), as opposed to an upstream licence text
# that only mentions FDK AAC (FFmpeg's own LICENSE.md says "The Fraunhofer FDK AAC and OpenSSL libraries are under licenses...").
FDK_INCLUDED_MARKS = (b'libfdk_aac', b'libfdk-aac', b'--enable-libfdk', b'fdk-aac')


def fdk_included_in_notices(folder):
    """For a bundled FFmpeg's notices folder only (D-432): True when a notice file is named like an FDK or Fraunhofer licence,
    is a link, or says FDK AAC is included in the build (its build options or library name). Upstream licence texts that only
    mention FDK AAC are allowed. The fetch path keeps the strict has_fdk_anywhere scan; this is a separate, named check."""
    for where, folders, files in os.walk(folder):
        for name in folders + files:
            full = os.path.join(where, name)
            if os.path.islink(full) or FDK_NAME.search(name):
                return True
            if os.path.isfile(full):
                with open(full, 'rb') as handle:
                    data = handle.read()
                if any(mark in data for mark in FDK_INCLUDED_MARKS):
                    return True
    return False


def main(argv):
    """Command line entry; returns the exit code."""
    # list PRODUCT
    if len(argv) == 2 and argv[0] == 'list':
        try:
            entries = for_product(argv[1])
        except PinError as error:
            print(str(error), file=sys.stderr)
            return 1
        for e in entries:
            print('\t'.join(e[f] for f in ('name', 'repo', 'tag', 'asset', 'sha256', 'binary', 'install', 'notices_folder')))
        return 0
    # scan PRODUCT FILE...
    if len(argv) >= 3 and argv[0] == 'scan':
        # Only the public product is scanned; Plus is allowed to have FDK.
        if argv[1] == 'public':
            for name in argv[2:]:
                if has_fdk_anywhere(name):
                    print(f'{name} contains FDK AAC code; the public build refuses it (D-333, D-422).', file=sys.stderr)
                    return 1
        return 0
    # scan-notices FOLDER: the notices folder of the app's own LGPL FFmpeg (see fdk_included_in_notices).
    if len(argv) == 2 and argv[0] == 'scan-notices':
        if fdk_included_in_notices(argv[1]):
            print(f'{argv[1]} says FDK AAC is included in this build; the standard app refuses it (D-117, D-403).', file=sys.stderr)
            return 1
        return 0
    print('usage: tool_pins.py list PRODUCT | scan PRODUCT PATH... | scan-notices FOLDER', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
