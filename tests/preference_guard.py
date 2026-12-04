# Run a Swift check program and fail if it made a preference file in the real home folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""macOS's preference service writes into the real ~/Library/Preferences whatever HOME says, and a file stays there after
the settings domain is removed. A check program must therefore keep its settings in memory (tests/memory_settings.swift).
Only names are listed; no file there is read, changed or deleted."""
import os
from pathlib import Path
import pwd
import subprocess
import time

REAL = Path(pwd.getpwuid(os.getuid()).pw_dir) / 'Library' / 'Preferences'


def names():
    try:
        return set(os.listdir(REAL))
    except OSError:
        return set()


def made_by(before, after, program, pid):
    """The new preference files that belong to this run: named after the program, or carrying its process number."""
    stem = Path(program).name
    return sorted(name for name in after - before
                  if name.startswith(stem) or f'-{pid}.' in name)


def run(case, command, timeout=180):
    """Run the program, then check (twice, as the preference service writes a little late) that it left nothing."""
    before = names()
    process = subprocess.Popen([str(part) for part in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    for wait in (0, 1.5):
        time.sleep(wait)
        left = made_by(before, names(), command[0], process.pid)
        case.assertEqual(left, [], f'the check program left preference files in {REAL}')
    return subprocess.CompletedProcess(command, process.returncode, out, err)
