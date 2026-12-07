#!/usr/bin/env python3
# Refresh the bundled IANA language subtag registry (src/language-subtag-registry.txt). Run by hand at a release step.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How it fits: src/language_tags.py reads the bundled copy (src/language-subtag-registry.txt) to validate and name BCP 47
# language tags such as "en-GB" or "zh-Hant". The registry changes a few times a year, so a person runs this script by hand
# as a release step. The registry format is defined by RFC 5646 (https://www.rfc-editor.org/rfc/rfc5646.html) and the file
# is published at https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry. The build never downloads anything, so a build is the same on every day and works offline.
"""Downloads the registry over HTTPS from IANA, checks its shape, and replaces the bundled copy only if it is sane.

    python3 tools/update_language_registry.py            download and replace
    python3 tools/update_language_registry.py --check    only print the bundled File-Date and its age
    python3 tools/update_language_registry.py --from FILE   use a file already downloaded (for tests)

Shape checks (the old file is kept when any fails): the first line is `File-Date: YYYY-MM-DD`, the file is not older than
the bundled one, records parse, and no fewer language, script, region and variant subtags than before. The difference
(added and deprecated subtags) is printed, to paste into the commit message. The build never downloads anything.

The registry is a Protocol Registry of IANA: "may be freely used by any party for any purpose" under CC0 1.0
(https://www.iana.org/help/licensing-terms)."""
# argparse: command-line options (https://docs.python.org/3/library/argparse.html).
import argparse
# datetime: dates for the age calculation (https://docs.python.org/3/library/datetime.html).
import datetime
# pathlib: file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# re: regular expressions to check the first line (https://docs.python.org/3/library/re.html).
import re
# sys: exit status and standard error (https://docs.python.org/3/library/sys.html).
import sys
# urllib.request: the download (https://docs.python.org/3/library/urllib.request.html).
import urllib.request

# The official IANA registry file. It is fixed here (never taken from user input) and uses HTTPS.
URL = 'https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry'
# The copy shipped in the app: two folders up from this script (tools/) then src/. resolve() makes the path absolute first.
BUNDLED = Path(__file__).resolve().parents[1] / 'src' / 'language-subtag-registry.txt'
# A sanity ceiling of 5 million bytes; the real file is well under that, so a larger reply means something is wrong.
MAX_BYTES = 5_000_000


# Read the facts the checks need out of a registry file. Input: the whole file as text. Output: a tuple of the File-Date
# string, a dict from record type ("language", "script", "region", "variant", "extlang", ...) to the set of lower-case
# subtags, and a set of "type:subtag" strings for records marked Deprecated. Raises ValueError when the first line is
# not the File-Date line or a record has no Type or Subtag/Tag. Records are separated by lines holding only "%%".
def summary(text):
    """(File-Date, {type: set of subtags}, {subtags marked Deprecated})."""
    # The file must start with 'File-Date: 2026-01-31' then a line '%%'. (The \n inside the pattern is a real newline.)
    if not re.match(r'File-Date: \d{4}-\d{2}-\d{2}\n%%\n', text):
        # Not a registry file.
        raise ValueError('The first line is not "File-Date: YYYY-MM-DD" followed by a record separator.')
    # First line, then everything after ": " is the date.
    date = text.split('\n', 1)[0].split(': ', 1)[1]
    # kinds: type -> subtags; deprecated: "type:subtag" for deprecated records.
    kinds, deprecated = {}, set()
    # One block per record. [1:] skips the File-Date header block before the first separator.
    for block in text.split('%%\n')[1:]:
        # Turn each "Name: value" line into a dict entry. Continuation lines (which begin with a space) are skipped. If a name repeats, such as Description, the last one wins, which does not matter for the fields used here.
        fields = dict(line.split(': ', 1) for line in block.splitlines() if ': ' in line and not line.startswith(' '))
        # Records have either a Subtag (a single subtag or range) or a Tag (whole-tag records such as grandfathered ones).
        kind, name = fields.get('Type'), fields.get('Subtag') or fields.get('Tag')
        # Every record needs both.
        if not kind or not name:
            # Not a sane file.
            raise ValueError('A record has no Type or no Subtag.')
        # Create the set for this type on first use, then add the lower-case subtag (case does not matter in language tags).
        kinds.setdefault(kind, set()).add(name.lower())
        # A Deprecated line gives the date the subtag was deprecated.
        if 'Deprecated' in fields:
            # Remember it as type:subtag.
            deprecated.add(f'{kind}:{name.lower()}')
    # The three results.
    return date, kinds, deprecated


# Decide whether a new registry file may replace the old one. Inputs: both files as text. Output: lines (strings) for the
# commit message. Raises ValueError, naming the problem, when the new file is older than the old one or has fewer
# language, script, region or variant subtags. The registry only ever adds or deprecates subtags, so fewer means damage.
def compare(old_text, new_text):
    """Raises ValueError when the new file is not a sane successor; returns the lines for the commit message."""
    # Facts about the new file.
    new_date, new_kinds, new_deprecated = summary(new_text)
    # Facts about the bundled file.
    old_date, old_kinds, old_deprecated = summary(old_text)
    # ISO dates sort correctly as text.
    if new_date < old_date:
        # Refuse an older file.
        raise ValueError(f'The new file ({new_date}) is older than the bundled one ({old_date}).')
    # Check the four main kinds of subtag.
    for kind in ('language', 'script', 'region', 'variant'):
        # .get(kind, ()) gives an empty collection when a kind is missing.
        if len(new_kinds.get(kind, ())) < len(old_kinds.get(kind, ())):
            # Refuse a smaller file.
            raise ValueError(f'The new file has fewer {kind} subtags than the bundled one.')
    # First line of the commit-message text.
    lines = [f'Language registry {old_date} to {new_date}.']
    # List what was added in each kind, in a stable order.
    for kind in sorted(new_kinds):
        # Set difference: subtags in the new file but not in the old one.
        added = sorted(new_kinds[kind] - old_kinds.get(kind, set()))
        # Say nothing about unchanged kinds.
        if added:
            # At most 40 names are listed, then " ...", to keep the message short.
            lines.append(f'Added {kind}: ' + ', '.join(added[:40]) + (' ...' if len(added) > 40 else ''))
    # Records that became deprecated since the bundled file.
    newly = sorted(new_deprecated - old_deprecated)
    # Only mention if any.
    if newly:
        # At most 40 listed.
        lines.append('Newly deprecated: ' + ', '.join(newly[:40]))
    # The report.
    return lines


# How many days old a registry file is. Inputs: text (the file); today (a date, only for tests; default is today).
# Output: whole days between File-Date and today (negative if the file is dated in the future).
def age_days(text, today=None):
    # Parse the "YYYY-MM-DD" File-Date.
    date = datetime.date.fromisoformat(summary(text)[0])
    # today or the real date; subtracting two dates gives a timedelta, whose .days is a whole number.
    return ((today or datetime.date.today()) - date).days


# Command-line entry point. Input: argv (a list of arguments, default sys.argv[1:]; tests pass their own). Output: the
# exit status, 0 for success and 1 when the new file was refused. Side effects: with no option it downloads the
# registry and may overwrite the bundled copy; --check only reads; --from reads a local file instead of downloading.
def main(argv=None):
    # The description is the first line of the module docstring.
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    # --check: print the age of the bundled file and stop (store_true makes it a True/False flag).
    parser.add_argument('--check', action='store_true')
    # --from FILE: use a downloaded file; dest names the attribute because "from" is a Python keyword.
    parser.add_argument('--from', dest='source')
    # Parse the command line (argparse exits with a usage message on a bad option).
    arguments = parser.parse_args(argv)
    # The current bundled registry.
    old_text = BUNDLED.read_text(encoding='utf-8')
    # Report only, change nothing.
    if arguments.check:
        # Age of the bundled file.
        days = age_days(old_text)
        # Say so, and nag after 180 days (about six months).
        print(f'Bundled File-Date {summary(old_text)[0]}, {days} days old' + (' (over 180: update it)' if days > 180 else ''))
        # Success.
        return 0
    # A local file was given (tests, or a manual download).
    if arguments.source:
        # Read it as UTF-8.
        new_text = Path(arguments.source).read_text(encoding='utf-8')
    # No file given: download.
    else:
        # A 60-second limit so a stalled connection cannot hang the release step. The with-statement closes the connection. The address is fixed, HTTPS only.
        with urllib.request.urlopen(URL, timeout=60) as reply:   # HTTPS only: the address above is fixed
            # Read at most one byte more than the limit so an oversized reply can be detected without downloading it all.
            new_text = reply.read(MAX_BYTES + 1).decode('utf-8')
        # More than the limit arrived.
        if len(new_text) > MAX_BYTES:
            # Refuse. NOTE: len() counts characters after decoding, while the read limit counts bytes, so the comparison is slightly loose for non-ASCII text (the registry is mostly ASCII).
            raise ValueError('The download is larger than expected.')
    # Run the safety checks.
    try:
        # Raises ValueError if the new file is not a sane successor.
        lines = compare(old_text, new_text)
    # Keep the old file.
    except ValueError as error:
        # Tell the person why, on standard error.
        print(f'Not replaced: {error}', file=sys.stderr)
        # Failure status.
        return 1
    # All checks passed: replace the bundled copy.
    BUNDLED.write_text(new_text, encoding='utf-8')
    # Print the summary to paste into the commit message.
    print('\n'.join(lines))
    # Success.
    return 0


# Run main only when executed as a script, not when imported by a test.
if __name__ == '__main__':
    # Pass main's result to the shell as the exit status.
    sys.exit(main())
