#!/usr/bin/env python3
# Refresh the bundled IANA language subtag registry (src/language-subtag-registry.txt). Run by hand at a release step.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Downloads the registry over HTTPS from IANA, checks its shape, and replaces the bundled copy only if it is sane.

    python3 tools/update_language_registry.py            download and replace
    python3 tools/update_language_registry.py --check    only print the bundled File-Date and its age
    python3 tools/update_language_registry.py --from FILE   use a file already downloaded (for tests)

Shape checks (the old file is kept when any fails): the first line is `File-Date: YYYY-MM-DD`, the file is not older than
the bundled one, records parse, and no fewer language, script, region and variant subtags than before. The difference
(added and deprecated subtags) is printed, to paste into the commit message. The build never downloads anything.

The registry is a Protocol Registry of IANA: "may be freely used by any party for any purpose" under CC0 1.0
(https://www.iana.org/help/licensing-terms)."""
import argparse
import datetime
from pathlib import Path
import re
import sys
import urllib.request

URL = 'https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry'
BUNDLED = Path(__file__).resolve().parents[1] / 'src' / 'language-subtag-registry.txt'
MAX_BYTES = 5_000_000


def summary(text):
    """(File-Date, {type: set of subtags}, {subtags marked Deprecated})."""
    if not re.match(r'File-Date: \d{4}-\d{2}-\d{2}\n%%\n', text):
        raise ValueError('The first line is not "File-Date: YYYY-MM-DD" followed by a record separator.')
    date = text.split('\n', 1)[0].split(': ', 1)[1]
    kinds, deprecated = {}, set()
    for block in text.split('%%\n')[1:]:
        fields = dict(line.split(': ', 1) for line in block.splitlines() if ': ' in line and not line.startswith(' '))
        kind, name = fields.get('Type'), fields.get('Subtag') or fields.get('Tag')
        if not kind or not name:
            raise ValueError('A record has no Type or no Subtag.')
        kinds.setdefault(kind, set()).add(name.lower())
        if 'Deprecated' in fields:
            deprecated.add(f'{kind}:{name.lower()}')
    return date, kinds, deprecated


def compare(old_text, new_text):
    """Raises ValueError when the new file is not a sane successor; returns the lines for the commit message."""
    new_date, new_kinds, new_deprecated = summary(new_text)
    old_date, old_kinds, old_deprecated = summary(old_text)
    if new_date < old_date:
        raise ValueError(f'The new file ({new_date}) is older than the bundled one ({old_date}).')
    for kind in ('language', 'script', 'region', 'variant'):
        if len(new_kinds.get(kind, ())) < len(old_kinds.get(kind, ())):
            raise ValueError(f'The new file has fewer {kind} subtags than the bundled one.')
    lines = [f'Language registry {old_date} to {new_date}.']
    for kind in sorted(new_kinds):
        added = sorted(new_kinds[kind] - old_kinds.get(kind, set()))
        if added:
            lines.append(f'Added {kind}: ' + ', '.join(added[:40]) + (' ...' if len(added) > 40 else ''))
    newly = sorted(new_deprecated - old_deprecated)
    if newly:
        lines.append('Newly deprecated: ' + ', '.join(newly[:40]))
    return lines


def age_days(text, today=None):
    date = datetime.date.fromisoformat(summary(text)[0])
    return ((today or datetime.date.today()) - date).days


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--from', dest='source')
    arguments = parser.parse_args(argv)
    old_text = BUNDLED.read_text(encoding='utf-8')
    if arguments.check:
        days = age_days(old_text)
        print(f'Bundled File-Date {summary(old_text)[0]}, {days} days old' + (' (over 180: update it)' if days > 180 else ''))
        return 0
    if arguments.source:
        new_text = Path(arguments.source).read_text(encoding='utf-8')
    else:
        with urllib.request.urlopen(URL, timeout=60) as reply:   # HTTPS only: the address above is fixed
            new_text = reply.read(MAX_BYTES + 1).decode('utf-8')
        if len(new_text) > MAX_BYTES:
            raise ValueError('The download is larger than expected.')
    try:
        lines = compare(old_text, new_text)
    except ValueError as error:
        print(f'Not replaced: {error}', file=sys.stderr)
        return 1
    BUNDLED.write_text(new_text, encoding='utf-8')
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main())
