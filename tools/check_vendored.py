#!/usr/bin/env python3
# Check that third_party/dmgbuild holds exactly the pinned files and nothing else (D-145, D-152).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Usage: python3 -I -S -B check_vendored.py FOLDER. Every file in the folder, at any depth, must be listed in its
SHA256SUMS with the right hash, and nothing else may be there: no extra file (such as a module that would be imported
first), no link and no folder of bytecode. Exit 0 when it is exactly as pinned."""
import hashlib
import os
import sys


def check(folder):
    problems = []
    listed = {}
    try:
        with open(os.path.join(folder, 'SHA256SUMS'), encoding='utf-8') as file:
            for line in file:
                parts = line.split(None, 1)
                if len(parts) == 2:
                    listed[parts[1].strip()] = parts[0]
    except OSError as error:
        return [f'SHA256SUMS cannot be read ({error})']
    present = set()
    for where, folders, files in os.walk(folder, followlinks=False):
        for name in folders + files:
            path = os.path.join(where, name)
            if os.path.islink(path):
                problems.append(f'{os.path.relpath(path, folder)} is a link')
        for name in files:
            relative = os.path.relpath(os.path.join(where, name), folder)
            if relative != 'SHA256SUMS':
                present.add(relative)
    for relative in sorted(present - set(listed)):
        problems.append(f'{relative} is not in the pinned list')
    for relative in sorted(set(listed) - present):
        problems.append(f'{relative} is missing')
    for relative in sorted(present & set(listed)):
        with open(os.path.join(folder, relative), 'rb') as file:
            if hashlib.sha256(file.read()).hexdigest() != listed[relative]:
                problems.append(f'{relative} has changed')
    return problems


if __name__ == '__main__':
    found = check(sys.argv[1])
    for line in found:
        print(line, file=sys.stderr)
    sys.exit(1 if found else 0)
