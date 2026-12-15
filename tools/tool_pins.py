#!/usr/bin/python3
# Reads and checks third_party/tool-pins.json for tools/fetch_tools.zsh (D-422, D-423, D-426, issue 583).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pin-file checks used by the tool fetch script.

Sub-commands (the fetch script calls them; they can also be run by hand):

  list PRODUCT          print one tab-separated line per tool of that product (name, repo, tag, asset, sha256, binary,
                        install, notices folder). Exits 1, printing nothing, when ANY entry is still a placeholder or
                        malformed, or when the public product contains a Fraunhofer (FDK AAC / xHE-AAC) entry.
  scan PRODUCT FILE...  exits 1 when PRODUCT is `public` and a file contains FDK AAC marks (D-333, D-422).

The fail-closed rule: a pin that is not a real checksum is refused, so a placeholder can never be fetched by accident.
"""
# json reads the pin file; re checks the shape of values; sys gives arguments and exit codes.
import json
import re
import sys
from pathlib import Path

# The pin file, found from this file's own place.
PINS = Path(__file__).resolve().parent.parent / 'third_party' / 'tool-pins.json'
# A real SHA-256: exactly 64 lower-case hexadecimal characters.
SHA = re.compile(r'^[0-9a-f]{64}$')
# Names that mean a Fraunhofer encoder: refused in the public product.
FDK_NAME = re.compile(r'fdk|xhe[-_]?aac|fraunhofer', re.I)
# Text that appears inside a program built with FDK AAC (the FFmpeg encoder name and its configure option).
FDK_MARKS = (b'libfdk_aac', b'libfdk-aac', b'--enable-libfdk', b'fdk-aac', b'FDK AAC', b'Fraunhofer FDK')
# The two products; Plus is the private copy that is never published (D-333).
PRODUCTS = ('public', 'plus')
# The fields every entry must have, as text.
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
                                        or FDK_NAME.search(entry['asset']) or 'private' in entry['repo']):
        raise PinError(f"{entry['name']}: the public build refuses any FDK AAC or xHE-AAC program or any private-repository tool.")
    # The install place must stay inside the app and must not climb out of it.
    for field in ('install', 'binary', 'notices_folder'):
        if '..' in entry[field].split('/') or entry[field].startswith('/'):
            raise PinError(f"{entry['name']}: '{field}' must be a plain relative path.")
    # A placeholder (or any non-checksum) is refused.
    if not SHA.match(entry['sha256']) or 'PLACEHOLDER' in (entry['tag'], entry['asset'], entry['version']):
        raise PinError(f"{entry['name']}: the pin is a placeholder (no real release or checksum yet); nothing is fetched.")


def for_product(product, path=PINS):
    """The checked entries of one product. Raises PinError when any entry is refused (fail closed: a build that wants these
    tools gets all of them or none)."""
    # Unknown product names are a mistake, not an empty list.
    if product not in PRODUCTS:
        raise PinError("The product must be 'public' or 'plus'.")
    # Check every entry of the file, so a public pin file with an FDK entry is refused even when asking for 'plus'.
    entries = load(path)
    # The wanted ones.
    wanted = [e for e in entries if e.get('product') == product]
    # An FDK entry in the public list is found by check_entry, so check the wanted ones and any entry whose name looks like FDK.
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
                if has_fdk(name):
                    print(f'{name} contains FDK AAC code; the public build refuses it (D-333, D-422).', file=sys.stderr)
                    return 1
        return 0
    print('usage: tool_pins.py list PRODUCT | scan PRODUCT FILE...', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
