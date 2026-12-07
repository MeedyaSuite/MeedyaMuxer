# Run a Swift check program and fail if it made a preference file in the real home folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""macOS's preference service writes into the real ~/Library/Preferences whatever HOME says, and a file stays there after
the settings domain is removed. A check program must therefore keep its settings in memory (tests/memory_settings.swift).
Only names are listed; no file there is read, changed or deleted."""
# Shared test helper used by tests that run a compiled Swift check program. macOS's preference service writes into the real
# Preferences folder whatever HOME is set to, so a check that touched preferences would leave junk files in the real home folder.
# run() runs the program and fails the test if any such file appeared. Only file names are listed; nothing is read, changed or deleted.
import os
from pathlib import Path
import pwd
import subprocess
import time

# The real preferences folder, found from the user database (pwd), not from $HOME, because HOME may be a scratch folder in tests.
REAL = Path(pwd.getpwuid(os.getuid()).pw_dir) / 'Library' / 'Preferences'


# Names of everything in the real preferences folder now; an unreadable or missing folder counts as empty (the check is then silently lenient).
def names():
    try:
        return set(os.listdir(REAL))
    except OSError:
        return set()


# Filters the new names down to those that belong to this run: they start with the program's name, or contain "-<pid>." (a process number the preference service adds).
def made_by(before, after, program, pid):
    """The new preference files that belong to this run: named after the program, or carrying its process number."""
    stem = Path(program).name
    return sorted(name for name in after - before
                  if name.startswith(stem) or f'-{pid}.' in name)


# Runs a program, waits for it, then checks twice (now and after 1.5 s, because the service writes late) that no preference file was left. case is the unittest TestCase whose assertEqual fails the test; returns a CompletedProcess with stdout and stderr. Raises TimeoutExpired (after killing the program) if it takes longer than timeout seconds.
def run(case, command, timeout=180):
    """Run the program, then check (twice, as the preference service writes a little late) that it left nothing."""
    before = names()
    # Popen (not run) so the process id is known for the file-name check.
    process = subprocess.Popen([str(part) for part in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # Kill the hung program and collect its pipes so no zombie is left, then re-raise so the test fails.
        process.kill()
        process.communicate()
        raise
    for wait in (0, 1.5):
        time.sleep(wait)
        left = made_by(before, names(), command[0], process.pid)
        case.assertEqual(left, [], f'the check program left preference files in {REAL}')
    return subprocess.CompletedProcess(command, process.returncode, out, err)
