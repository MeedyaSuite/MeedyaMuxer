#!/usr/bin/env python3
# Check that third_party/dmgbuild holds exactly the pinned files and nothing else (D-145, D-152).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Usage: python3 -I -S -B check_vendored.py FOLDER. Every file in the folder, at any depth, must be listed in its
SHA256SUMS with the right hash, and nothing else may be there: no extra file (such as a module that would be imported
first), no link and no folder of bytecode. Exit 0 when it is exactly as pinned."""
# How this file fits: tools/make_dmg.zsh runs it (python3 -I -S -B: isolated, no site packages, no bytecode files) on
# third_party/dmgbuild before dmgbuild is used, so a build never runs vendored code that differs from what was reviewed
# (decisions D-145 and D-152). SHA256SUMS lines look like "<64 hex characters>  <path relative to the folder>". Problems are
# printed one per line to standard error; exit status 0 means exactly as pinned, 1 means at least one problem.
# hashlib gives SHA-256 (https://docs.python.org/3/library/hashlib.html); os walks the folder; sys gives arguments and exit.
# Limit: SHA256SUMS itself cannot vouch for itself, so it is protected by being committed to the repository.
import hashlib
# os: walk the folder and join paths.
import os
# sys: command-line argument, standard error and exit status.
import sys


# Compare a folder with its pinned list. Input: folder path. Output: a list of problem texts (empty when it matches).
# Reads every file in full to hash it; writes nothing.
def check(folder):
    # Collected problem messages.
    problems = []
    # Map of relative path -> expected hash read from SHA256SUMS.
    listed = {}
    # If the list is missing or unreadable that is the only problem reported.
    try:
        # Open the list as UTF-8 text; the with-statement closes it even on error.
        with open(os.path.join(folder, 'SHA256SUMS'), encoding='utf-8') as file:
            # One line per file.
            for line in file:
                # Split into at most two parts on whitespace: the hash, then the rest of the line (the path, which may contain spaces).
                parts = line.split(None, 1)
                # Ignore lines that do not have both parts (blank lines).
                if len(parts) == 2:
                    # Remember the expected hash by path.
                    listed[parts[1].strip()] = parts[0]
    # Cannot read the list (missing, permission): report it and stop.
    except OSError as error:
        # Return it at once as the single problem.
        return [f'SHA256SUMS cannot be read ({error})']
    # Relative paths of files actually found.
    present = set()
    # Walk every level; followlinks=False means a link to a folder is listed but never entered, so nothing outside the folder is read.
    for where, folders, files in os.walk(folder, followlinks=False):
        # Check folders and files together for links.
        for name in folders + files:
            # Full path of this entry.
            path = os.path.join(where, name)
            # Any symbolic link (to a file or folder) is not allowed.
            if os.path.islink(path):
                # Report it relative to the folder.
                problems.append(f'{os.path.relpath(path, folder)} is a link')
        # Now only the files.
        for name in files:
            # Path relative to the folder, the form SHA256SUMS uses.
            relative = os.path.relpath(os.path.join(where, name), folder)
            # The list is not hashed against itself.
            if relative != 'SHA256SUMS':
                # Remember the file.
                present.add(relative)
    # Files on disk that the list does not name (set difference, sorted so the output is stable).
    for relative in sorted(present - set(listed)):
        # Report each extra file.
        problems.append(f'{relative} is not in the pinned list')
    # Files named in the list that are not on disk.
    for relative in sorted(set(listed) - present):
        # Report each missing file.
        problems.append(f'{relative} is missing')
    # Files that are both listed and present.
    for relative in sorted(present & set(listed)):
        # Open it as bytes for hashing.
        with open(os.path.join(folder, relative), 'rb') as file:
            # Hash the whole file and compare the hex text with the pinned hash.
            if hashlib.sha256(file.read()).hexdigest() != listed[relative]:
                # A mismatch: the file was changed.
                problems.append(f'{relative} has changed')
    # Return every problem found.
    return problems


# Run the check only when started as a program.
if __name__ == '__main__':
    # Check the folder named by the first command-line argument.
    found = check(sys.argv[1])
    # Print each problem on standard error, so standard output stays empty.
    for line in found:
        # A non-empty list is a failure.
        print(line, file=sys.stderr)
    # Exit 1 when there were problems, else 0.
    sys.exit(1 if found else 0)
