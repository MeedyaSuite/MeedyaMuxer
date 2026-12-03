# Stop a running remux or join without leaving part-written or half-published files.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app asks the worker to stop with SIGTERM.

Before anything is published, stopping ends the running tools and raises Cancelled, so every
staging folder is removed on the way out. While a file is being published, or an original is
being moved to the Trash, the request waits. After the output has been published it is too late
to stop, and the job finishes normally.
"""
from contextlib import contextmanager
import os
import signal
import stat
import subprocess
import tempfile
import threading
import time

# Exit status of a worker that stopped because it was asked to.
STOPPED = 130
# Seconds a tool is given to end before it is forced to.
PATIENCE = 10


class Cancelled(BaseException):
    """Not an Exception, so that ordinary error handling does not swallow a request to stop."""


_state = {'destination': None, 'committed': False, 'protected': 0, 'waiting': False, 'stopping': False}


def reset():
    _state.update(destination=None, committed=False, protected=0, waiting=False, stopping=False)


# Listen for a request to stop. The worker leads its own process group, so its tools can be ended together.
def enable():
    reset()
    try:
        os.setpgrp()
    except OSError:
        pass
    signal.signal(signal.SIGTERM, _requested)


# Name the new file this job will publish. Once it exists, the job can no longer be stopped.
def watch(destination):
    _state['destination'] = destination


# The file now named, so that a job inside another job can put the outer one back afterwards.
def watched():
    return _state['destination']


# Record a publication that a new file cannot show, such as replacing the original.
def commit():
    _state['committed'] = True


def published():
    destination = _state['destination']
    return _state['committed'] or destination is not None and os.path.lexists(destination)


# Hold back a request to stop while files are being published or moved.
@contextmanager
def unstoppable():
    _state['protected'] += 1
    try:
        yield
    finally:
        _state['protected'] -= 1
    # Reached only when the block succeeded. A failure inside it is reported as that failure.
    if not _state['protected'] and _state['waiting']:
        _state['waiting'] = False
        _stop()


# A staging folder that a stop cannot strand: one arriving while it is made waits until it is cleaned up for.
@contextmanager
def staging(prefix, folder):
    _state['protected'] += 1
    try:
        holder = tempfile.TemporaryDirectory(prefix=prefix, dir=folder)
    finally:
        _state['protected'] -= 1
    try:
        if not _state['protected'] and _state['waiting']:
            _state['waiting'] = False
            _stop()
        yield holder.name
    finally:
        remove_folder(holder.name)
        holder._finalizer.detach()


# Remove a staging folder even when something in it cannot be deleted at first (a "deny delete" access rule, or a
# locked flag). A folder that still cannot be removed is reported plainly and never hides the error that ended the
# job, which a failure raised from here would do.
def _unlock(path, subprocess):
    """Clear access rules, locked flags and missing permissions on what is inside a staging folder, but never on a file with
    another name elsewhere (a hard link to the file that was published): its mode and flags belong to that file, so changing
    them from here would change the person's published file. Such an entry is only unlinked by the removal itself."""
    def run(command, targets):
        for start in range(0, len(targets), 100):
            try:
                subprocess.run(command + targets[start:start + 100], capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                pass

    def clear(targets):
        run(['/bin/chmod', '-N'], targets)
        run(['/usr/bin/chflags', 'nouchg,noschg'], targets)
        run(['/bin/chmod', 'u+rwX'], targets)

    def visit(folder):
        clear([folder])   # first, so that the folder can be listed
        files = []
        try:
            entries = list(os.scandir(folder))
        except OSError:
            return
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode):
                visit(entry.path)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                files.append(entry.path)
        clear(files)

    visit(str(path))


def remove_folder(path):
    import shutil
    import subprocess
    for attempt in range(2):
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if attempt == 0:
                _unlock(path, subprocess)
    _say(f'The temporary folder {path} could not be removed. It holds only copies; you can move it to the Trash.')
    return False


# Remove the staging folders a crashed or killed worker left behind, once they are a day old (so that none in use by
# another running job is touched).
def sweep_staging(prefix, folder, age=86400):
    import time
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 0
    removed = 0
    for entry in entries:
        try:
            if entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False) \
                    and time.time() - entry.stat(follow_symlinks=False).st_mtime > age and remove_folder(entry.path):
                removed += 1
        except OSError:
            continue
    return removed


# Call as the job ends. A late request must not kill a worker that has already reported its result,
# and no tool may outlive a stopped worker.
def finish():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if not _state['stopping'] or os.getpgrp() != os.getpid():
        return
    deadline = time.monotonic() + PATIENCE
    while _tools() and time.monotonic() < deadline:
        time.sleep(0.1)
    _signal_tools(signal.SIGKILL)


def _say(message):
    # A signal can arrive while print() is writing, so write to the descriptor directly.
    try:
        os.write(1, (message + '\n').encode())
    except OSError:
        pass


def _requested(*_):
    if _state['stopping']:
        return
    if _state['protected']:
        _state['waiting'] = True
        _say('Stop requested. Finishing the current step first…')
        return
    _stop()


def _tools():
    """Process IDs of everything this worker started that is still running."""
    result = subprocess.run(('/usr/bin/pgrep', '-g', str(os.getpgrp())), capture_output=True, text=True)
    return [int(line) for line in result.stdout.split() if int(line) != os.getpid()]


def _signal_tools(number):
    # Without its own group, signalling the group could reach the app itself.
    if os.getpgrp() != os.getpid():
        return
    for process in _tools():
        try:
            os.kill(process, number)
        except OSError:
            pass


def _stop():
    if published():
        _say('The output is already saved, so this job will finish.')
        return
    _state['stopping'] = True
    _say('Stopping…')
    _signal_tools(signal.SIGTERM)
    timer = threading.Timer(PATIENCE, _signal_tools, (signal.SIGKILL,))
    timer.daemon = True
    timer.start()
    raise Cancelled()
