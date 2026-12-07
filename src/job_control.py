# Stop a running remux or join without leaving part-written or half-published files.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app asks the worker to stop with SIGTERM.

Before anything is published, stopping ends the running tools and raises Cancelled, so every
staging folder is removed on the way out. While a file is being published, or an original is
being moved to the Trash, the request waits. After the output has been published it is too late
to stop, and the job finishes normally.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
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


# Every kind of working folder the app makes, and the job it belongs to. staging() refuses any other name, so that a
# new kind cannot be left out of the search for folders an interrupted job left behind (D-147).
KINDS = {
    '.meedya-job-': 'Remux', '.meedya-join-': 'Join', '.meedya-remux-': 'Remux', '.meedya-audio-': 'Audio copy',
    '.meedya-copy-': 'Plain copy', '.meedya-splice-': 'Spliced recording', '.meedya-programmes-': 'Channel copies',
    '.meedya-apple-': 'Apple spatial copy', '.meedya-tv-': 'Television recording copy',
    '.meedya-ts-': 'Transport stream copy', '.meedya-trim-': 'Trimmed section copy', '.meedya-chapters-': 'Chapter save', '.chap-': 'Chapters for a new file',
    '.meedya-metadata-': 'Metadata save', '.remux-titles-': 'Track titles', '.remux-captions-': 'Captions',
    '.meedya-captions-': 'Settings of the Advanced workflow', '.library-package-': 'Library package',
    'mp4-offset-tool-': 'FLAC removal',
}
MARKER = '.meedya-working.json'
LOCK = '.meedya-working.lock'
# What a folder holds. Only a folder that holds nothing but copies is ever cleared without asking.
COPIES = 'only copies'
ORIGINAL = 'the only good copy while an original was being replaced'
FINISHED = 'a finished, checked file that was not yet saved'

# The folders this worker holds now: {path: lock file descriptor}.
_active = {}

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
    # A logout or a closed terminal ends the job as Stop does.
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number, _requested)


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
    if prefix not in KINDS:
        raise ValueError(f'"{prefix}" is not a listed kind of working folder (job_control.KINDS).')
    _state['protected'] += 1
    try:
        holder = tempfile.TemporaryDirectory(prefix=prefix, dir=folder)
        _hold(holder.name, prefix)
    finally:
        _state['protected'] -= 1
    try:
        if not _state['protected'] and _state['waiting']:
            _state['waiting'] = False
            _stop()
        yield holder.name
    finally:
        _release(holder.name)
        marker = read_marker(holder.name)
        if marker and marker.get('holds') == ORIGINAL:
            # The original is only in the Trash and this folder holds the checked copy: it is kept, and said so.
            _say(f'The folder {holder.name} was kept: it holds the only copy of the saved file until the original is put '
                 'back. The app offers to move it to the Trash when it next starts.')
        elif remove_folder(holder.name):
            forget(holder.name)
        holder._finalizer.detach()


def _process_start(pid):
    """When a process began, as ps words it; '' when there is no such process."""
    try:
        return subprocess.run(('/bin/ps', '-o', 'lstart=', '-p', str(int(pid))), capture_output=True,
                              text=True, timeout=30).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return ''


def _write_marker(path, marker):
    staged = os.path.join(path, MARKER + '.new')
    with open(staged, 'w', encoding='utf-8') as file:
        json.dump(marker, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(staged, os.path.join(path, MARKER))


def _hold(path, prefix):
    """Mark a new working folder as the app's own and in use. A drive that cannot take the marker or the lock still
    gets its job done; the folder is then never cleared automatically."""
    try:
        descriptor = os.open(os.path.join(path, LOCK), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            pass
        _active[path] = descriptor
        _write_marker(path, {'app': 'MeedyaMuxer', 'name': os.path.basename(path), 'kind': prefix,
                             'pid': os.getpid(), 'started': _process_start(os.getpid()), 'holds': COPIES})
    except OSError:
        pass
    _record(add=path)


def _release(path):
    descriptor = _active.pop(path, None)
    if descriptor is not None:
        os.close(descriptor)


def read_marker(path):
    """The marker of a working folder the app made, or None: missing, a link, unreadable or about another folder."""
    place = os.path.join(path, MARKER)
    try:
        if not stat.S_ISREG(os.lstat(place).st_mode):
            return None
        with open(place, encoding='utf-8') as file:
            marker = json.load(file)
    except (OSError, ValueError):
        return None
    if not isinstance(marker, dict) or marker.get('app') != 'MeedyaMuxer' or marker.get('name') != Path(path).name:
        return None
    return marker


def in_use(path, marker):
    """Whether a running process holds the folder: its lock, or the process that made it, still the same one."""
    try:
        place = os.path.join(path, LOCK)
        if stat.S_ISREG(os.lstat(place).st_mode):
            descriptor = os.open(place, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except BlockingIOError:
                return True
            except OSError:
                pass
            finally:
                os.close(descriptor)
    except OSError:
        pass
    started = marker.get('started')
    return bool(started) and _process_start(marker.get('pid', 0)) == started


@contextmanager
def precious(why, containing=None):
    """While this runs, the working folders (or the one containing a file) hold more than copies, so an interrupted
    job's folder is kept. When the block fails with the original only in the Trash, the mark stays and the folder is
    not removed; for any other kind, a failure puts the mark back, as the checked file was not yet in use."""
    changed = []
    for path in list(_active):
        if containing is None or str(Path(containing)).startswith(path + os.sep):
            marker = read_marker(path)
            if marker and marker.get('holds') == COPIES:
                try:
                    _write_marker(path, dict(marker, holds=why))
                    changed.append(path)
                except OSError:
                    pass
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        if not (failed and why == ORIGINAL):
            for path in changed:
                marker = read_marker(path)
                if marker:
                    try:
                        _write_marker(path, dict(marker, holds=COPIES))
                    except OSError:
                        pass


def _registry():
    return Path.home() / 'Library/Application Support/MacRemuxHelper/working-folders.json'


def recorded():
    """The working folders recorded as in progress."""
    try:
        found = json.loads(_registry().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [item for item in found if isinstance(item, str)] if isinstance(found, list) else []


def _record(add=None, drop=None):
    place = _registry()
    try:
        place.parent.mkdir(parents=True, exist_ok=True)
        with open(place.with_suffix('.lock'), 'a') as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            found = [item for item in recorded() if item != drop and item != add]
            if add:
                found.append(add)
            staged = place.with_suffix(f'.{os.getpid()}.new')
            staged.write_text(json.dumps(found), encoding='utf-8')
            os.replace(staged, place)
    except OSError:
        pass


def forget(path):
    _record(drop=str(path))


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
            if not (entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False)):
                continue
            # Never by age alone (D-147): only a folder with the app's own marker that holds only copies and that no
            # running job uses. Any other is offered by leftovers.tidy.
            marker = read_marker(entry.path)
            if not marker or marker.get('holds') != COPIES or in_use(entry.path, marker):
                continue
            if time.time() - entry.stat(follow_symlinks=False).st_mtime > age and remove_folder(entry.path):
                forget(entry.path)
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
