# Run a Swift check program and fail if it made a preference file in the real home folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""macOS's preference service writes into the real ~/Library/Preferences whatever HOME says, and a file stays there after
the settings domain is removed. A check program must therefore keep its settings in memory (tests/memory_settings.swift).
Only names are listed; no file there is read, changed or deleted."""
# Shared test helper used by tests that run a compiled Swift check program. macOS's preference service writes into the real
# Preferences folder whatever HOME is set to, so a check that touched preferences would leave junk files in the real home folder.
# run() runs the program and fails the test if any such file appeared. Only file names are listed; nothing is read, changed or deleted.
import os
# Path builds file paths.
from pathlib import Path
# pwd reads the user database (the real home folder, whatever HOME says).
import pwd
# subprocess starts the check program.
import subprocess
# time provides the waits.
import time

# The real preferences folder, found from the user database (pwd), not from $HOME, because HOME may be a scratch folder in tests.
REAL = Path(pwd.getpwuid(os.getuid()).pw_dir) / 'Library' / 'Preferences'


# Names of everything in the real preferences folder now; an unreadable or missing folder counts as empty (the check is then silently lenient).
def names():
    try:
        # List the file names in the preferences folder.
        return set(os.listdir(REAL))
    # An unreadable or missing folder...
    except OSError:
        # ...counts as empty.
        return set()


# Filters the new names down to those that belong to this run: they start with the program's name, or contain "-<pid>." (a process number the preference service adds).
def made_by(before, after, program, pid):
    """The new preference files that belong to this run: named after the program, or carrying its process number."""
    # The program's file name without its folder.
    stem = Path(program).name
    # Only names that appeared since before, that start with the program's name or contain its process number.
    return sorted(name for name in after - before
                  if name.startswith(stem) or f'-{pid}.' in name)


# Runs a program, waits for it, then checks twice (now and after 1.5 s, because the service writes late) that no preference file was left. case is the unittest TestCase whose assertEqual fails the test; returns a CompletedProcess with stdout and stderr. Raises TimeoutExpired (after killing the program) if it takes longer than timeout seconds.
def run(case, command, timeout=180):
    """Run the program, then check (twice, as the preference service writes a little late) that it left nothing."""
    # Names present before the program starts.
    before = names()
    # Popen (not run) so the process id is known for the file-name check.
    process = subprocess.Popen([str(part) for part in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        # Wait for the program to finish, up to the timeout, collecting its output.
        out, err = process.communicate(timeout=timeout)
    # The program ran too long.
    except subprocess.TimeoutExpired:
        # Kill the hung program and collect its pipes so no zombie is left, then re-raise so the test fails.
        process.kill()
        # Collect whatever output remains so no pipe is left open.
        process.communicate()
        # Re-raise the timeout so the test fails.
        raise
    # Check immediately and again after 1.5 seconds.
    for wait in (0, 1.5):
        # Wait before this check.
        time.sleep(wait)
        # The new preference files that belong to this program.
        left = made_by(before, names(), command[0], process.pid)
        # Fail the test if there are any.
        case.assertEqual(left, [], f'the check program left preference files in {REAL}')
    # Return the result in the same shape as subprocess.run.
    return subprocess.CompletedProcess(command, process.returncode, out, err)
