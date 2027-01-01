# Stop a running remux or join without leaving part-written or half-published files.
# Copyright © 2026 MWBM Partners. All rights reserved.

# Where this fits: remux_helper.py (the worker the app launches for each job) calls enable() at start, watch() and
# commit() around publishing, unstoppable() and staging() around risky steps, and finish() at the end. The same
# module also keeps the marker and lock files that let the app find, and safely clear, working folders an interrupted
# job left behind (D-147); leftovers.tidy offers the ones this module will not clear by itself.
# Library pages: https://docs.python.org/3/library/signal.html, https://docs.python.org/3/library/fcntl.html,
# https://docs.python.org/3/library/contextlib.html, https://docs.python.org/3/library/tempfile.html
"""The app asks the worker to stop with SIGTERM.

Before anything is published, stopping ends the running tools and raises Cancelled, so every
staging folder is removed on the way out. While a file is being published, or an original is
being moved to the Trash, the request waits. After the output has been published it is too late
to stop, and the job finishes normally.
"""
# Standard-library modules: contextlib for with-block helpers, fcntl for file locks, json for the marker files, os and
# pathlib for files and processes, signal for stop requests, stat for file-type tests, subprocess to run helper commands,
# tempfile for working folders, threading for the kill timer, time for deadlines.
from contextlib import contextmanager
# atexit lets paused tools carry on however the worker ends (https://docs.python.org/3/library/atexit.html).
import atexit
# errno names the "no space" error (https://docs.python.org/3/library/errno.html).
import errno
# fcntl takes file locks (https://docs.python.org/3/library/fcntl.html).
import fcntl
# json reads and writes the marker files (https://docs.python.org/3/library/json.html).
import json
# os gives file and process calls (https://docs.python.org/3/library/os.html).
import os
# Path builds file paths (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# signal sends stop signals (https://docs.python.org/3/library/signal.html).
import signal
# stat tests file types (https://docs.python.org/3/library/stat.html).
import stat
# subprocess runs helper commands (https://docs.python.org/3/library/subprocess.html).
import subprocess
# tempfile makes working folders (https://docs.python.org/3/library/tempfile.html).
import tempfile
# threading runs the kill timer (https://docs.python.org/3/library/threading.html).
import threading
# time gives deadlines (https://docs.python.org/3/library/time.html).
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
    # The scratch folder for writing MKV/MKA music tags (#391); kept in the job's staging area so a stop or failure cleans it.
    '.meedya-music-': 'Music tag copy',
    # The scratch folder of Fix streaming layout (D-596): the repaired copy is built here, so clean-up finds a leftover.
    '.meedya-layout-': 'Streaming layout fix',
    # The copy that states the picture shape you chose (#791) is built and checked here.
    '.meedya-shape-': 'Picture shape statement',
}
# The name of the marker file written inside every working folder.
MARKER = '.meedya-working.json'
# The name of the lock file used with the marker.
LOCK = '.meedya-working.lock'
# A job that relies on space macOS can clear (D-633): pause its tools when the drive is nearly full, so the
# system has time to clear, and carry on when it has or after a wait. Bytes and seconds, chosen from one measured Mac.
PAUSE_BELOW = 5 * 1000 ** 3
RESUME_AT = 8 * 1000 ** 3
WORTH_WAITING = 1000 ** 3
CLEAR_WAIT = 180
POLL = 0.5


# Shared by every guard, so that one cannot act while another is part way through.
_guard_lock = threading.RLock()


# The pause rule, kept apart from the thread so it can be tested with stand-in figures. read_free gives the bytes free
# now, read_expected what macOS still expects to clear, send a signal to the tools.
class SpaceGuard:
    def __init__(self, read_free, read_expected, send, say, clock=time.monotonic):
        self.read_free, self.read_expected, self.send, self.say, self.clock = read_free, read_expected, send, say, clock
        # When the pause began or space last rose; None when not paused.
        self.since = None
        self.seen = 0
        # Set after a wait that brought nothing, until there is room again.
        self.gave_up = False
        self.released = False
        # step and release may run on different threads; a signal handler may call release, so the lock is re-entrant.
        self.lock = _guard_lock

    def step(self):
        with self.lock:
            if self.released:
                return
            try:
                free = self.read_free()
                if self.since is not None:
                    if free >= RESUME_AT:
                        self._carry_on('Space was cleared. Carrying on.')
                    elif free > self.seen:
                        self.since, self.seen = self.clock(), free
                        self.send(signal.SIGSTOP)
                    elif self.clock() - self.since >= CLEAR_WAIT:
                        self.gave_up = True
                        self._carry_on('macOS has not cleared more space. Carrying on; the job stops cleanly if the drive fills.')
                    else:
                        # Again, for a tool started since the pause began.
                        self.send(signal.SIGSTOP)
                elif free >= RESUME_AT:
                    self.gave_up = False
                elif free < PAUSE_BELOW and not self.gave_up and self.read_expected() >= WORTH_WAITING:
                    self.since, self.seen = self.clock(), free
                    self.send(signal.SIGSTOP)
                    self.say('The drive is nearly full. Waiting for macOS to clear space…')
            # A drive that cannot be measured must not leave the tools paused.
            except OSError:
                if self.since is not None:
                    self._carry_on(None)

    def _carry_on(self, words):
        self.since = None
        self.send(signal.SIGCONT)
        if words:
            self.say(words)

    # Carry on and stay out of the way: the job is ending or being stopped.
    def release(self):
        with self.lock:
            self.released = True
            if self.since is not None:
                self._carry_on(None)


# The guards now watching, one for each drive.
_guards = {}


# Watch the drive holding folder for the rest of this job. Asking again for the same drive keeps the one guard but
# reads through the newest folder, because the first one may have been removed since.
def arm_space_guard(folder, read_free, read_expected):
    try:
        key = os.stat(folder).st_dev
    except OSError:
        key = str(folder)
    if key in _guards and not _guards[key].released:
        with _guard_lock:
            _guards[key].read_free, _guards[key].read_expected = read_free, read_expected
        return
    guard = _guards[key] = SpaceGuard(read_free, read_expected, _signal_tools, _say)

    def watch_drive():
        while not guard.released:
            guard.step()
            time.sleep(POLL)

    # A daemon thread ends with the worker; atexit below makes sure nothing is left paused first.
    threading.Thread(target=watch_drive, daemon=True).start()


# Let every paused tool carry on.
def release_space_guards():
    for guard in list(_guards.values()):
        guard.release()


atexit.register(release_space_guards)


# What a folder holds. Only a folder that holds nothing but copies is ever cleared without asking.
COPIES = 'only copies'
# How many times remove_folder tries before it gives up (a paired ExFAT/FAT32 file can vanish under a delete, S1 D-606).
REMOVE_ATTEMPTS = 5
# A folder holding the original that is being replaced: the only good copy, so it is never cleared without asking.
ORIGINAL = 'the only good copy while an original was being replaced'
# A folder holding a finished, checked file that was not yet saved.
FINISHED = 'a finished, checked file that was not yet saved'

# The folders this worker holds now: {path: lock file descriptor}.
# Folders this worker has made and still holds; the lock descriptor must stay open for the lock to stay held.
_active = {}
# The working folders made by staging that are still open (whether or not their marker could be written).
_open = set()

# The worker's stop state, one dict because signal handlers cannot easily share plain globals:
# destination is the file this job will publish; committed is True once a publication a new file cannot show has
# happened; protected counts the steps now holding back a stop; waiting is True when a stop arrived during one;
# stopping is True once the stop has begun.
_state = {'destination': None, 'committed': False, 'protected': 0, 'waiting': False, 'stopping': False, 'saved': None}


# Put the stop state back to its start values. Called by enable() so a second job in the same process begins clean.
def reset():
    # dict.update with keyword arguments replaces each named entry.
    _state.update(destination=None, committed=False, protected=0, waiting=False, stopping=False, saved=None)


# Listen for a request to stop. The worker leads its own process group, so its tools can be ended together.
# Set up stop handling for this worker. Inputs: none. Side effects: resets the state, makes this process the leader of
# its own process group (so tools it starts can be signalled together) and installs the signal handlers.
def enable():
    # Begin from a clean state.
    reset()
    # Becoming a group leader can fail (for example if this process already is one, or a session leader); that is harmless.
    try:
        # os.setpgrp() puts this process in a new process group named after its own process ID.
        os.setpgrp()
    # Becoming a group leader failed, which is harmless.
    except OSError:
        # Nothing to do: finish() and _signal_tools check the group again before signalling.
        pass
    # A logout or a closed terminal ends the job as Stop does.
    # Terminate (Stop button), hangup (terminal closed) and interrupt (Control-C) all mean "stop this job".
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        # Run _requested when one of those signals arrives.
        signal.signal(number, _requested)


# Name the new file this job will publish. Once it exists, the job can no longer be stopped.
# Name the file this job will publish. Parameter destination: its path. Once the file exists, published() is True and
# the job can no longer be stopped.
def watch(destination):
    # Remember the path.
    _state['destination'] = destination


# The file now named, so that a job inside another job can put the outer one back afterwards.
# Return the watched path (or None), so a job inside another job can put the outer one back afterwards.
def watched():
    # Return it.
    return _state['destination']


# Record a publication that a new file cannot show, such as replacing the original.
# Declare that the output is published even though no new file shows it (for example the original was replaced).
def commit():
    # After this, a stop request no longer stops the job.
    _state['committed'] = True


# Record that a finished, checked result is already in place at a path although the job could still be stopped (a package
# folder in the person's chosen folder), so that a stop carried out afterwards says what exists instead of 'Nothing was saved'.
# Parameter path: the finished file or folder. It does not make the job unstoppable.
def note_saved(path):
    # Remember the path as text.
    _state['saved'] = str(path)


# The path given to note_saved, or None when nothing finished is in place. Used to word the message after a stop.
def saved_path():
    # The remembered path.
    return _state['saved']


# Whether it is too late to stop: a publication was declared, or the watched file now exists. Returns True or False.
def published():
    # The path being watched, if any.
    destination = _state['destination']
    # os.path.lexists is True for a broken symbolic link too, which still counts as a file made.
    return _state['committed'] or destination is not None and os.path.lexists(destination)


# Hold back a request to stop while files are being published or moved.
# Context manager (a with-block helper, https://docs.python.org/3/library/contextlib.html) that holds back a stop
# while files are being published or moved. A stop that arrives inside it waits until the block ends.
@contextmanager
def unstoppable():
    # One more protecting step is active (a counter, so blocks can be nested).
    _state['protected'] += 1
    # try/finally so the counter always goes back down.
    try:
        # The with-block body runs here.
        yield
    # Leave protection whether the body worked or failed.
    finally:
        # One fewer protecting step.
        _state['protected'] -= 1
    # Reached only when the block succeeded. A failure inside it is reported as that failure.
    # If no protecting step remains and a stop was asked for meanwhile, carry it out now.
    if not _state['protected'] and _state['waiting']:
        # Clear the waiting flag so the stop is carried out once.
        _state['waiting'] = False
        # _stop raises Cancelled, which leaves the with-statement's surroundings.
        _stop()


# Context manager that makes a temporary working folder and removes it again. The stop is held back while the folder is
# being made so a stop cannot strand it, and is carried out once cleanup is arranged.
# Parameter prefix: one of the KINDS keys, used as the folder name start.
# Parameter folder: the folder to make it in.
# Yields the new folder's path. Raises ValueError for a prefix that is not in KINDS.
# Side effects: creates a folder with a marker and lock; records it in the registry; removes it afterwards unless it
# holds the only good copy (ORIGINAL). While it is open it is also listed in _open, so precious can refuse to start a risky
# step when the folder's marker cannot be written.
# A staging folder that a stop cannot strand: one arriving while it is made waits until it is cleaned up for.
@contextmanager
def staging(prefix, folder):
    # Refuse a kind that is not listed, so every kind can be found when leftovers are searched for (D-147).
    if prefix not in KINDS:
        # Say which name is wrong and where to add it.
        raise ValueError(f'"{prefix}" is not a listed kind of working folder (job_control.KINDS).')
    # Hold back a stop while the folder is being made.
    _state['protected'] += 1
    # try/finally so the protection is always released.
    try:
        # Make the folder; its name starts with the prefix. The object is kept so it can be detached below.
        holder = tempfile.TemporaryDirectory(prefix=prefix, dir=folder)
        # Mark it as the app's own and in use (marker, lock, registry entry).
        _hold(holder.name, prefix)
        # List it as open, whether or not marking worked, so precious can see a folder whose marker is missing.
        _open.add(holder.name)
    # Release the protection whether or not that worked.
    finally:
        # Step the counter back down.
        _state['protected'] -= 1
    # This second try/finally covers the use of the folder.
    try:
        # If a stop arrived while the folder was being made, and nothing else protects, carry it out now: the cleanup below
        # still runs because we are inside the try.
        if not _state['protected'] and _state['waiting']:
            # Clear the waiting flag.
            _state['waiting'] = False
            # Carry out the stop (raises Cancelled).
            _stop()
        # Give the caller the folder path.
        yield holder.name
    # Whatever happened, tidy up.
    finally:
        # No longer open.
        _open.discard(holder.name)
        # Release the lock this process held on the folder.
        _release(holder.name)
        # Read its marker to see what the folder holds now.
        marker = read_marker(holder.name)
        # If the folder holds the only good copy while an original is being replaced, it must not be removed.
        if marker and marker.get('holds') == ORIGINAL:
            # Only when the original really is in the Trash (note_original_moved) is the strong sentence true. When nothing
            # reported where the original is, the folder is still kept, in case it is the only copy, and the wording says so.
            if marker.get('inTrash') is True:
                # The original is only in the Trash and this folder holds the checked copy: it is kept, and said so.
                _say(f'The folder {holder.name} was kept: it holds the only copy of the saved file until the original is put '
                     'back. The app offers to move it to the Trash when it next starts.')
            # The state was not reported: keep the folder, but do not claim what is not known.
            else:
                # Neutral wording.
                _say(f'The folder {holder.name} was kept in case it holds the only copy of the saved file. '
                     'The app offers to move it to the Trash when it next starts.')
        # Otherwise remove the folder; remove_folder reports plainly if it cannot.
        elif remove_folder(holder.name):
            # Removed: drop it from the registry of working folders.
            forget(holder.name)
        # Stop TemporaryDirectory from trying to delete the folder again when it is garbage-collected. NOTE: this uses the
        # private _finalizer attribute, which Python could change in a later version.
        holder._finalizer.detach()


# Ask the system when a process began, as the ps command prints it. The start time tells a new process that reuses a
# process ID apart from the one that made a folder. Parameter pid: process ID (converted to an integer).
# Returns the text, or '' when there is no such process or ps fails.
def _process_start(pid):
    """When a process began, as ps words it; '' when there is no such process."""
    # Any failure to run ps means unknown.
    try:
        # /bin/ps -o lstart= prints only the start time with no heading; capture_output and text return it as a string; the
        # timeout stops a stuck ps from hanging the job.
        return subprocess.run(('/bin/ps', '-o', 'lstart=', '-p', str(int(pid))), capture_output=True,
                              text=True, timeout=30).stdout.strip()
    # Failure of ps, a bad pid or a timeout all give no answer.
    except (OSError, ValueError, subprocess.SubprocessError):
        # Empty text means unknown, which in_use treats as not the same process.
        return ''


# Write a working folder's marker file safely. Parameter path: the folder. Parameter marker: a dict of facts about it.
# Raises OSError if it cannot be written. The file is written under another name, flushed to disk, then renamed over
# the real one, so a reader never sees half a file.
def _write_marker(path, marker):
    # The temporary name beside the real marker.
    staged = os.path.join(path, MARKER + '.new')
    # with-statement closes the file even if an error is raised.
    with open(staged, 'w', encoding='utf-8') as file:
        # Write the dict as JSON text.
        json.dump(marker, file)
        # Push Python's buffer to the operating system.
        file.flush()
        # Force the operating system to write it to the disk, so a crash cannot leave an empty marker.
        os.fsync(file.fileno())
    # Atomically replace the real marker with the finished file.
    os.replace(staged, os.path.join(path, MARKER))


# Mark a new working folder as the app's own and in use: make and lock a lock file, write the marker, and record the
# folder in the registry. Parameter path: the folder. Parameter prefix: its kind. Errors from a drive that cannot take
# the marker or lock are ignored, so the job still runs; the folder is then never cleared automatically.
def _hold(path, prefix):
    """Mark a new working folder as the app's own and in use. A drive that cannot take the marker or the lock still
    gets its job done; the folder is then never cleared automatically."""
    # All of this is best effort.
    try:
        # Create the lock file; O_EXCL makes it fail if it exists already and 0o600 gives only the owner access.
        descriptor = os.open(os.path.join(path, LOCK), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        # A failure to lock is allowed.
        try:
            # flock takes an exclusive lock (LOCK_EX) without waiting (LOCK_NB). The lock lasts while the descriptor stays open and
            # is dropped by the system if this process dies, which is how another process can tell the job is still running.
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Some drives (network or exFAT) refuse locks.
        except OSError:
            # Carry on without the lock.
            pass
        # Keep the open descriptor so the lock stays held.
        _active[path] = descriptor
        # The marker says which app made the folder, its name, kind, the process ID and start time of the maker, and what it holds.
        _write_marker(path, {'app': 'MeedyaMuxer', 'name': os.path.basename(path), 'kind': prefix,
                             'pid': os.getpid(), 'started': _process_start(os.getpid()), 'holds': COPIES})
    # A drive that will not take the lock file or marker: continue.
    except OSError:
        # The folder is then not marked, so nothing clears it automatically.
        pass
    # Add the folder to the registry whether or not marking worked.
    _record(add=path)


# Let go of a folder: close its lock descriptor, which releases the lock. Parameter path: the folder.
def _release(path):
    # Take it out of the active list; None if it was never held.
    descriptor = _active.pop(path, None)
    # Only close a real descriptor.
    if descriptor is not None:
        # Closing the file descriptor drops the lock.
        os.close(descriptor)


# Read a working folder's marker. Parameter path: the folder. Returns the marker dict, or None if it is missing, a link,
# unreadable, not from this app, or names a different folder (a copied folder).
def read_marker(path):
    """The marker of a working folder the app made, or None: missing, a link, unreadable or about another folder."""
    # Where the marker should be.
    place = os.path.join(path, MARKER)
    # Any file problem means no marker.
    try:
        # Accept only a regular file; a symbolic link could point somewhere else.
        if not stat.S_ISREG(os.lstat(place).st_mode):
            # Not a regular file: no marker.
            return None
        # Open as UTF-8 text.
        with open(place, encoding='utf-8') as file:
            # Parse the JSON text.
            marker = json.load(file)
    # A missing file, a permission problem or bad JSON.
    except (OSError, ValueError):
        # No usable marker.
        return None
    # It must be a dict from MeedyaMuxer and must name the folder it is in; a folder copied elsewhere is not trusted.
    if not isinstance(marker, dict) or marker.get('app') != 'MeedyaMuxer' or marker.get('name') != Path(path).name:
        # Not ours.
        return None
    # Hand back the marker.
    return marker


# Decide whether a running process holds a working folder. Parameter path: the folder. Parameter marker: its marker dict.
# Returns True if its lock is held by someone, or the process that made it is still running with the same start time.
def in_use(path, marker):
    """Whether a running process holds the folder: its lock, or the process that made it, still the same one."""
    # File problems mean the lock cannot be tested; fall back to the process check.
    try:
        # Where the lock file is.
        place = os.path.join(path, LOCK)
        # Only test a regular file.
        if stat.S_ISREG(os.lstat(place).st_mode):
            # O_NOFOLLOW refuses to open a symbolic link, so a planted link cannot be used.
            descriptor = os.open(place, os.O_RDONLY | os.O_NOFOLLOW)
            # Make sure the descriptor is closed.
            try:
                # Try to take the lock without waiting.
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # If it was taken, nobody else holds it: release it again straight away.
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            # BlockingIOError is raised when another process holds the lock.
            except BlockingIOError:
                # In use.
                return True
            # Any other problem testing the lock is not proof of anything.
            except OSError:
                # Carry on to the process check.
                pass
            # Always close the descriptor.
            finally:
                # Close it.
                os.close(descriptor)
    # Lock file missing or unreadable.
    except OSError:
        # Fall through to the process check.
        pass
    # The start time recorded in the marker.
    started = marker.get('started')
    # Same process: ps gives the same start time as the marker. A reused process ID has a different start time.
    return bool(started) and _process_start(marker.get('pid', 0)) == started


# Context manager that marks working folders as holding more than copies while a risky step runs. Parameter why:
# what they now hold (ORIGINAL or FINISHED). Parameter containing: if given, only the folder that contains this file
# is marked; otherwise every folder this worker holds. Side effects: rewrites markers. If the block fails with the
# original only in the Trash (why == ORIGINAL) the mark stays; otherwise it goes back to COPIES afterwards.
# Fails closed for ORIGINAL: when a folder in scope cannot be marked (no readable marker, or the marker cannot be
# rewritten), RuntimeError is raised BEFORE the block runs, so nothing is moved while the folder with the checked copy
# could still be deleted as a mere copy. For FINISHED a folder that cannot be marked is left alone (the block still runs).
@contextmanager
def precious(why, containing=None):
    """While this runs, the working folders (or the one containing a file) hold more than copies, so an interrupted
    job's folder is kept. When the block fails with the original only in the Trash, the mark stays and the folder is
    not removed; for any other kind, a failure puts the mark back, as the checked file was not yet in use. For ORIGINAL a
    folder that cannot be marked stops the job before anything is moved."""
    # The folders whose marker was changed, so they can be put back.
    changed = []
    # Whether a folder could not be marked.
    unmarked = False
    # A folder of this job that has no readable marker cannot be protected, so it would be deleted as a mere copy.
    if why == ORIGINAL:
        # Copy of the set, because it might change while looping.
        for path in list(_open):
            # Same scope test as below.
            if containing is None or str(Path(containing)).startswith(path + os.sep):
                # No usable marker means it cannot be marked.
                if read_marker(path) is None:
                    # Fail closed.
                    unmarked = True
    # Copy of the keys, because the dict might change while looping.
    for path in list(_active):
        # All folders when containing is None; otherwise only the folder holding that file (path prefix test with a separator).
        if containing is None or str(Path(containing)).startswith(path + os.sep):
            # Read the folder's marker.
            marker = read_marker(path)
            # Only change a folder that holds just copies.
            if marker and marker.get('holds') == COPIES:
                # Writing may fail on a drive that cannot take it.
                try:
                    # dict(marker, holds=why) makes a changed copy of the marker.
                    _write_marker(path, dict(marker, holds=why))
                    # Remember that this one was changed.
                    changed.append(path)
                # Cannot write: that folder stays unmarked.
                except OSError:
                    # For ORIGINAL that is a refusal (below); for FINISHED it only means it will not be cleared automatically.
                    unmarked = True
    # Fail closed: put back what was changed and stop before the block moves anything.
    if unmarked and why == ORIGINAL:
        # Put each changed folder back to copies (best effort).
        for path in changed:
            # Read the current marker.
            marker = read_marker(path)
            # Only if still valid.
            if marker:
                # Best effort.
                try:
                    # Back to copies.
                    _write_marker(path, dict(marker, holds=COPIES))
                # Cannot write.
                except OSError:
                    # Stays protected, the safe side.
                    pass
        # Plain message; nothing has been moved yet.
        raise RuntimeError('The working folder could not be marked as protected, so nothing was changed. '
                           'Check that the drive can be written to and try again.')
    # Whether the block failed, used below.
    failed = False
    # try/finally so the marks are handled whatever happens.
    try:
        # The with-block body runs here.
        yield
    # BaseException so that Cancelled (which is not an Exception) is seen as well.
    except BaseException:
        # Remember the failure.
        failed = True
        # Pass the same error on.
        raise
    # Always runs, success or failure.
    finally:
        # Keep the mark only when the original is in the Trash and the block failed; every other case goes back to COPIES.
        if not (failed and why == ORIGINAL):
            # Put each changed folder back.
            for path in changed:
                # Read the current marker (it might be gone).
                marker = read_marker(path)
                # Only if still a valid marker.
                if marker:
                    # Best effort.
                    try:
                        # Write it back with holds=COPIES.
                        _write_marker(path, dict(marker, holds=COPIES))
                    # Cannot write.
                    except OSError:
                        # Leave it; it stays protected, which is the safe side.
                        pass


# Report that the original has been moved to the Trash, so the working folder with the checked copy holds the only copy.
# Parameter containing: as for precious. Side effects: adds inTrash=True to the markers of folders that hold ORIGINAL.
def note_original_moved(containing=None):
    """The original is now only in the Trash: the folder holding the checked copy is kept, and the message may say so."""
    # Mark the folders (a marker that cannot be written leaves the neutral wording and the folder kept).
    _set_in_trash(True, containing)


# Report that the original is back in place (or nothing was moved), so the working folder holds only copies again.
# Parameter containing: as for precious. Side effects: puts folders that hold ORIGINAL back to COPIES, so the folder is
# cleaned up as usual and the "holds the only copy" sentence is not shown.
def note_original_in_place(containing=None):
    """The original is in its place: the working folder holds only copies again and may be removed."""
    # Put the folders back.
    _set_in_trash(False, containing)


# Report that the new file is now in place although publishing then raised an error, so the working folder holds only a
# duplicate (or nothing). Parameter containing: as for precious. Side effects: puts folders that hold ORIGINAL back to
# COPIES, so the folder is cleaned up as usual and no "only copy" sentence is shown. Call it only when the new file is
# really at its place (the checked copy is the same file or is gone); the original stays in the Trash.
def note_replacement_in_place(containing=None):
    """The new file is at its place: the working folder holds no needed copy and may be removed."""
    # Same marker change as for an original that is back in place.
    _set_in_trash(False, containing)


# Shared worker for the two functions above. Parameter in_trash: True or False. Parameter containing: folder filter.
def _set_in_trash(in_trash, containing):
    # Copy of the keys, because the dict might change while looping.
    for path in list(_active):
        # All folders when containing is None; otherwise only the folder holding that file.
        if containing is None or str(Path(containing)).startswith(path + os.sep):
            # Read the folder's marker.
            marker = read_marker(path)
            # Only a folder marked as holding the original is changed.
            if marker and marker.get('holds') == ORIGINAL:
                # Writing may fail on a drive that cannot take it.
                try:
                    # In the Trash: keep the mark and say so. In place: back to copies only.
                    _write_marker(path, dict(marker, inTrash=True) if in_trash else dict(marker, holds=COPIES, inTrash=False))
                # Cannot write: the folder stays marked ORIGINAL, which is the safe side (it is kept).
                except OSError:
                    # Nothing more to do.
                    pass


# Where the registry of working folders is: a JSON list kept in the person's Library/Application Support folder, so the
# app can find folders after a crash.
def _registry():
    # Path.home() is the person's home folder.
    return Path.home() / 'Library/Application Support/MacRemuxHelper/working-folders.json'


# The folder paths recorded as in progress. Returns a list of strings; an unreadable or wrongly shaped registry gives [].
def recorded():
    """The working folders recorded as in progress."""
    # Read errors mean an empty list.
    try:
        # Read the file and parse the JSON.
        found = json.loads(_registry().read_text(encoding='utf-8'))
    # Missing file, unreadable, or bad JSON.
    except (OSError, ValueError):
        # Nothing recorded.
        return []
    # Only strings from a list are kept; anything else is ignored.
    return [item for item in found if isinstance(item, str)] if isinstance(found, list) else []


# Change the registry: remove drop and add add. Parameter add: a path to add. Parameter drop: a path to remove.
# Side effects: rewrites the registry file under a lock, writing a new file and renaming it. Errors are ignored: the
# registry is a help for finding folders, not required for the job.
def _record(add=None, drop=None):
    # The registry path.
    place = _registry()
    # Best effort.
    try:
        # Make the folder for the registry if needed.
        place.parent.mkdir(parents=True, exist_ok=True)
        # A separate lock file, opened for append (creates it), so two workers do not rewrite the registry at once.
        with open(place.with_suffix('.lock'), 'a') as guard:
            # Wait for the exclusive lock; it is released when the file closes at the end of the with.
            fcntl.flock(guard, fcntl.LOCK_EX)
            # Current entries, without the one being dropped and without a copy of the one being added.
            found = [item for item in recorded() if item != drop and item != add]
            # If there is a path to add.
            if add:
                # Append it.
                found.append(add)
            # A temporary file name that includes this process's ID so two workers never clash.
            staged = place.with_suffix(f'.{os.getpid()}.new')
            # Write the JSON list.
            staged.write_text(json.dumps(found), encoding='utf-8')
            # Atomically put the new file in place.
            os.replace(staged, place)
    # Registry problems must never stop a job.
    except OSError:
        # Ignore them.
        pass


# Take a folder out of the registry. Parameter path: the folder (any path-like value).
def forget(path):
    # Remove it from the list.
    _record(drop=str(path))


# Remove a staging folder even when something in it cannot be deleted at first (a "deny delete" access rule, or a
# locked flag). A folder that still cannot be removed is reported plainly and never hides the error that ended the
# job, which a failure raised from here would do.
# Clear access rules, locked flags and missing permissions inside a staging folder so it can be deleted.
# Parameter path: the staging folder. Parameter subprocess: the subprocess module, passed in by remove_folder (the name
# shadows the module-level import inside this function). Never touches a file with another name elsewhere (a hard link
# to the published file): that is only unlinked by the removal itself. Errors are ignored; the removal reports failure.
def _unlock(path, subprocess):
    """Clear access rules, locked flags and missing permissions on what is inside a staging folder, but never on a file with
    another name elsewhere (a hard link to the file that was published): its mode and flags belong to that file, so changing
    them from here would change the person's published file. Such an entry is only unlinked by the removal itself."""
    # Run a command on files in groups, so the command line never gets too long.
    def run(command, targets):
        # 100 targets at a time.
        for start in range(0, len(targets), 100):
            # Failure to run is ignored.
            try:
                # Append the group of file names to the command; timeout stops a stuck tool from hanging the job.
                subprocess.run(command + targets[start:start + 100], capture_output=True, timeout=60)
            # A missing tool or a failed run does not matter here.
            except (OSError, subprocess.SubprocessError):
                # Carry on.
                pass

    # Clear every obstacle on the named files.
    def clear(targets):
        # chmod -N removes access-control lists (the macOS "deny delete" rules).
        run(['/bin/chmod', '-N'], targets)
        # chflags removes the user-immutable and system-immutable (locked) flags.
        run(['/usr/bin/chflags', 'nouchg,noschg'], targets)
        # chmod u+rwX gives the owner read and write, and execute on folders.
        run(['/bin/chmod', 'u+rwX'], targets)

    # Walk one folder: clear it, then each file inside it, then the folders inside.
    def visit(folder):
        clear([folder])   # first, so that the folder can be listed
        # Collects the plain files to clear.
        files = []
        # Listing may fail.
        try:
            # os.scandir lists the entries.
            entries = list(os.scandir(folder))
        # Cannot list: stop here.
        except OSError:
            # Give up on this folder.
            return
        # Look at each entry.
        for entry in entries:
            # Reading its information may fail.
            try:
                # follow_symlinks=False looks at a link itself and not at what it points to.
                info = entry.stat(follow_symlinks=False)
            # Entry vanished or unreadable.
            except OSError:
                # Skip it.
                continue
            # A real folder.
            if stat.S_ISDIR(info.st_mode):
                # Go into it.
                visit(entry.path)
            # A plain file with only one name: a file with more names is a hard link that may be the published file, so it is left alone.
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                # Collect it.
                files.append(entry.path)
        # Clear all the plain files together.
        clear(files)

    # Start with the staging folder itself.
    visit(str(path))


# Delete a working folder and everything in it. Parameter path: the folder. Returns True when it is gone, False (after
# saying so) when it still cannot be removed. Does not raise, so it never hides the error that ended the job.
# On ExFAT and FAT32 macOS keeps a file's extended attributes in a paired "._name" file that is deleted together with its
# partner, so shutil.rmtree can meet a missing file part-way and raise FileNotFoundError while the folder is still there.
# That is therefore "gone" only when the folder itself no longer exists; otherwise it is tried again (S1, D-606).
def remove_folder(path):
    # Imported here, only when needed.
    import shutil
    # The module is imported again here so it is passed to _unlock.
    import subprocess
    # Up to five attempts: the first failure also clears flags and rules.
    for attempt in range(REMOVE_ATTEMPTS):
        # Try to delete the folder and everything in it.
        try:
            # shutil.rmtree deletes recursively (https://docs.python.org/3/library/shutil.html).
            shutil.rmtree(path)
            # Done.
            return True
        # A missing file part-way is "removed" only when the folder itself is gone.
        except FileNotFoundError:
            # lexists does not follow a link, so a dangling name still counts as present.
            if not os.path.lexists(path):
                # Really gone.
                return True
            # Still there: a paired file vanished under rmtree. Try again after a short pause.
            time.sleep(0.05)
        # Something could not be deleted.
        except OSError as error:
            # Only after the first failure.
            if attempt == 0:
                # Clear access rules and flags, then the loop tries again.
                _unlock(path, subprocess)
            # A completely full drive can refuse a delete for a moment (D-633).
            if error.errno == errno.ENOSPC:
                time.sleep(1)
    # Still failing after every attempt: say so plainly.
    _say(f'The temporary folder {path} could not be removed. It holds only copies; you can move it to the Trash.')
    # Report failure.
    return False


# Remove the staging folders a crashed or killed worker left behind, once they are a day old (so that none in use by
# another running job is touched).
# Parameter prefix: the kind of folder (a KINDS key). Parameter folder: where to look. Parameter age: seconds old
# before removal (default 86400, one day). Returns how many folders were removed.
def sweep_staging(prefix, folder, age=86400):
    # Imported here to keep the module's top light.
    import time
    # Listing may fail.
    try:
        # List the folder's entries.
        entries = list(os.scandir(folder))
    # Cannot list: nothing removed.
    except OSError:
        # Zero removed.
        return 0
    # Count of removed folders.
    removed = 0
    # Go through each entry.
    for entry in entries:
        # Any error on one entry skips only that entry.
        try:
            # Only real folders (not links) whose name starts with the prefix are candidates.
            if not (entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False)):
                # Skip others.
                continue
            # Never by age alone (D-147): only a folder with the app's own marker that holds only copies and that no
            # running job uses. Any other is offered by leftovers.tidy.
            # Read its marker.
            marker = read_marker(entry.path)
            # Skip a folder with no valid marker, or one holding more than copies, or one still in use.
            if not marker or marker.get('holds') != COPIES or in_use(entry.path, marker):
                # Skip it.
                continue
            # Old enough by last-modified time (st_mtime, seconds since 1970) and successfully removed.
            if time.time() - entry.stat(follow_symlinks=False).st_mtime > age and remove_folder(entry.path):
                # Take it out of the registry.
                forget(entry.path)
                # Count it.
                removed += 1
        # An unreadable entry.
        except OSError:
            # Move on to the next.
            continue
    # Hand back the count.
    return removed


# Call as the job ends. A late request must not kill a worker that has already reported its result,
# and no tool may outlive a stopped worker.
# No inputs. Waits up to PATIENCE seconds for the tools to end, then forces them to.
def finish():
    # Ignore any further stop request from now on.
    release_space_guards()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    # Only a worker that was stopped, and that leads its own process group, needs to end tools.
    if not _state['stopping'] or os.getpgrp() != os.getpid():
        # Nothing to do.
        return
    # The time after which tools are forced to end.
    deadline = time.monotonic() + PATIENCE
    # Wait while tools remain and the time has not passed.
    while _tools() and time.monotonic() < deadline:
        # Poll every tenth of a second.
        time.sleep(0.1)
    # Force whatever remains to end (SIGKILL cannot be caught).
    _signal_tools(signal.SIGKILL)


# Print a message to the app. Parameter message: the text. It writes straight to standard output.
def _say(message):
    # A signal can arrive while print() is writing, so write to the descriptor directly.
    # Writing may fail if the pipe has gone.
    try:
        # os.write to descriptor 1 (standard output) is safe inside a signal handler, unlike print.
        os.write(1, (message + '\n').encode())
    # The app has gone: nothing to tell.
    except OSError:
        # Ignore.
        pass


# Signal handler for the stop signals. Parameter *_: the signal number and frame, which are not used.
# Either begins the stop now, or, when a protected step is running, notes that a stop is waiting.
def _requested(*_):
    # Already stopping: ignore repeats.
    if _state['stopping']:
        # Nothing more to do.
        return
    # A protected step is running (publishing, moving to the Trash).
    # Whatever happens next, nothing stays paused.
    release_space_guards()
    if _state['protected']:
        # Remember it, so the stop is carried out when the step ends.
        _state['waiting'] = True
        # Tell the person.
        _say('Stop requested. Finishing the current step first…')
        # Do not stop yet.
        return
    # Not protected: stop now (raises Cancelled).
    _stop()


# List the process IDs of everything in this worker's process group other than the worker. Returns a list of ints.
def _tools():
    """Process IDs of everything this worker started that is still running."""
    # pgrep -g lists the processes in a process group.
    # In its own session, so that pausing the tools never pauses the helper that lists them.
    result = subprocess.run(('/usr/bin/pgrep', '-g', str(os.getpgrp())), capture_output=True, text=True,
                            start_new_session=True)
    # Turn each output line into an integer, leaving out this process itself.
    return [int(line) for line in result.stdout.split() if int(line) != os.getpid()]


# Send a signal to every tool the worker started. Parameter number: the signal, such as signal.SIGTERM.
def _signal_tools(number):
    # Without its own group, signalling the group could reach the app itself.
    # This process does not lead its own group.
    if os.getpgrp() != os.getpid():
        # Do nothing.
        return
    # Each other process in the group.
    for process in _tools():
        # It may already have ended.
        try:
            # os.kill sends the signal.
            os.kill(process, number)
        # Already ended, or not allowed.
        except OSError:
            # Ignore and carry on.
            pass


# Whether a stop arrived while a step was holding it back, so that a long wait inside such a step can end.
def stop_waiting():
    return _state['waiting']


# Carry out a stop: raises Cancelled (not returned) so the job unwinds and its cleanup runs. If the output is already
# published it does nothing but say so. Side effects: asks the tools to end, and starts a timer that kills them after
# PATIENCE seconds if they have not.
def _stop():
    # Too late to stop.
    if published():
        # Tell the person.
        _say('The output is already saved, so this job will finish.')
        # Return and let the job finish.
        return
    # Remember that the stop has begun.
    _state['stopping'] = True
    # Tell the person.
    _say('Stopping…')
    # Ask every tool to end politely (SIGTERM).
    _signal_tools(signal.SIGTERM)
    # A paused tool does not act on the request until it carries on (D-633).
    release_space_guards()
    _signal_tools(signal.SIGCONT)
    # After PATIENCE seconds, force them with SIGKILL if still running.
    timer = threading.Timer(PATIENCE, _signal_tools, (signal.SIGKILL,))
    # A daemon timer does not keep the program alive.
    timer.daemon = True
    # Start the countdown.
    timer.start()
    # Cancelled is a BaseException, so ordinary error handling does not swallow it.
    raise Cancelled()
