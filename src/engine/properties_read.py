# Read one file for the Properties tab: tools in parallel with time limits, partial results, a cache (D-192).
# Copyright © 2026 MWBM Partners. All rights reserved.

# Where this fits: remux_helper.py's --properties command builds the plan (the tool commands and checks) and calls
# read_properties here; the result is a model dict made by properties_model.build_model and written to a JSON file that
# the Properties tab reads. The design is D-192; the one-short-line output rule is D-150.
# Library pages: https://docs.python.org/3/library/subprocess.html, https://docs.python.org/3/library/concurrent.futures.html,
# https://docs.python.org/3/library/threading.html, https://docs.python.org/3/library/signal.html,
# https://ffmpeg.org/ffprobe.html
"""`remux_helper.py --properties <absolute path>` is built on this module (docs/plans/properties-view.md, section 3).

Flow: FFprobe, MediaInfo (JSON, text and full text) run at once, each its own program in its own process group, with a
time limit and a cap on the output it may produce. As soon as FFprobe and MediaInfo JSON are in (or have failed), the
model is merged and published as revision 1. Then our own checks run in parallel, each with its own limit, and revision 2
is published. Whatever did not finish is stopped and named in the Sources list and in a notice.

Each revision goes to a file and only one short line is printed (MEEDYA_PROPERTIES_FILE=<path>), so no large line ever
goes through the pipe (D-150). Complete results are cached under a key made from the file's identity and the versions of
the tools; a failed or timed-out source is never cached, so it is tried again next time.

This module reads no media itself: the tools do, and the checks the caller hands in (properties_ours.py) read bounded
pieces. Python 3.9 compatible (the app runs /usr/bin/python3).
"""
# Standard-library modules: hashlib for the cache key, json for reading and writing models, os/pathlib/stat/tempfile for
# files, signal for ending tool process groups, subprocess to run the tools, threading for the output readers,
# time for limits, concurrent.futures for running our own checks side by side.
import hashlib
# json parses JSON text (https://docs.python.org/3/library/json.html).
import json
# os gives environment and process-group calls (https://docs.python.org/3/library/os.html).
import os
# Path builds file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# signal sends the stop signals to a tool's process group (https://docs.python.org/3/library/signal.html).
import signal
# stat reads file mode bits (https://docs.python.org/3/library/stat.html).
import stat
# subprocess starts the external tools (https://docs.python.org/3/library/subprocess.html).
import subprocess
# tempfile makes temporary folders and files (https://docs.python.org/3/library/tempfile.html).
import tempfile
# threading runs the readers of tool output (https://docs.python.org/3/library/threading.html).
import threading
# time measures the limits (https://docs.python.org/3/library/time.html).
import time
# ThreadPoolExecutor runs functions on a small pool of threads.
from concurrent.futures import ThreadPoolExecutor
# Renamed so it is not confused with the built-in TimeoutError: it is what future.result(timeout=) raises (on Python
# 3.9 it is a separate class from the built-in one).
from concurrent.futures import TimeoutError as FutureTimeout

# properties_model builds and shapes the merged result (SCHEMA is its version number, also part of the cache key).
import properties_model

# Seconds one outside program (FFprobe or MediaInfo) may run before it is stopped.
TOOL_LIMIT = 30
# Seconds one of our own checks may run before it is given up.
OUR_LIMIT = 30
# Seconds the whole read may take before our checks stop waiting.
OVERALL_LIMIT = 60
# Most bytes of standard output one program may produce (64 MiB); more stops the program.
OUTPUT_CAP = 64 * 1024 * 1024
# Most bytes of error text kept from one program (64 KiB).
ERROR_CAP = 64 * 1024
# The cache keeps at most this many result files.
CACHE_ENTRIES = 200
# The cache keeps at most this many bytes (100 MiB).
CACHE_BYTES = 100 * 1024 * 1024
# Exit status of a worker stopped on request (130 is the usual value for a Control-C style stop). Reason not recorded
# for why this module defines it; remux_helper.py reads it as properties_read.STOPPED.
STOPPED = 130


# The outcome of running one program. state is one of done, failed, timedOut or missing; out is its standard output
# (bytes); err is its error text; seconds is how long it took; message is a plain sentence for the person when it did
# not finish well.
class ToolResult:
    # Stores the five results. Inputs: `state` (done, failed, timedOut or missing), `out` (standard output bytes), `err` (error text),
    # `seconds` (how long it ran) and `message` (a plain sentence for the person when it did not finish well).
    def __init__(self, state, out=b'', err='', seconds=0.0, message=''):
        # Store all five values on the object in one line (tuple assignment).
        self.state, self.out, self.err, self.seconds, self.message = state, out, err, seconds, message


# Programs now running that this module started, so stop_all can end them.
children = []
# Lock for that list. It is re-entrant (RLock), so a stop request that arrives while this thread holds it cannot deadlock.
children_lock = threading.RLock()   # re-entrant, so a stop request that arrives while this thread holds it cannot deadlock
# The locale every program is run in (stated, never inherited).
LOCALE = 'en_US.UTF-8'


# Build the environment for a program. Parameter base: a dict to start from, or None for this process's environment.
# Returns a new dict (the original is not changed).
def tool_env(base=None):
    """The environment for a program we run: the locale is stated, never inherited, so a tool prints the same text (and
    the same decimal point and encoding) whatever the person's own settings are."""
    # Copy the environment so the caller's dict is not changed.
    env = dict(os.environ if base is None else base)
    # LC_ALL overrides every other locale setting.
    env['LC_ALL'] = LOCALE
    # LANG is set as well for programs that read only it.
    env['LANG'] = LOCALE
    # Hand the new environment to the caller.
    return env


# Keep the real Popen class, so tracking can be switched on and off by replacing subprocess.Popen.
_real_popen = subprocess.Popen
# Tracking state: count is how many reads are running; stopping is True once a stop began; worker is True when this
# process is the --properties worker (tracking then stays on until the process ends).
_tracking = {'count': 0, 'stopping': False, 'worker': False}


# A Popen that records itself in children and starts every program in its own session. It is installed in place of
# subprocess.Popen while a read runs, so programs started by our checks are tracked too.
class TrackedPopen(_real_popen):
    """Every program started while a read is running (ours, or one a check starts itself) is put in its own process group
    and written in `children`, so stopping the read stops it too."""

    # Start a program. Raises OSError if a stop has already begun.
    def __init__(self, args, *more, **options):
        # After a stop, nothing new may start.
        if _tracking['stopping']:   # the read is over or was stopped: a check that wakes up late starts nothing
            # OSError is what callers of Popen already expect when a program cannot start.
            raise OSError('The read has stopped, so no new program is started.')
        # start_new_session=True makes the program lead its own process group, so killpg ends it and its children together.
        options.setdefault('start_new_session', True)
        # If the caller did not give an environment, use the fixed locale one.
        if options.get('env') is None:
            # tool_env() gives the fixed-locale environment, so tool output is always in the same language and number format.
            options['env'] = tool_env()
        # Start the program with the real Popen code.
        super().__init__(args, *more, **options)
        # Take the lock before changing the list.
        with children_lock:
            # Forget programs that have ended (poll() is None while still running).
            children[:] = [c for c in children if c.poll() is None]
            # Add this new process to the tracked list so stop_all can end it.
            children.append(self)


# Switch the module into worker mode (see the docstring). No inputs.
def worker_mode():
    """The `--properties` command is a program that ends by itself with os._exit: from here on every program is tracked
    until it ends, and none is started once stopping has begun."""
    # Switch tracking on for the whole run: this command ends the worker with os._exit, so nothing else would clean up.
    _tracking['worker'] = True
    # Start tracking and never stop it, because the process ends with os._exit.
    track_programs(True)


# Switch tracking of started programs on or off. Parameter on: True to start a tracked read, False to end one. Calls
# nest, so tracking stays on until every read has ended, unless worker mode keeps it on.
def track_programs(on):
    # Change the shared state under the lock.
    with children_lock:
        # The first read to start clears any stop left from before.
        if on and _tracking['count'] == 0:
            # A new first read forgets any stop left over from an earlier one.
            _tracking['stopping'] = False
        # In worker mode, ending a read does not switch tracking off.
        if not on and _tracking['worker']:
            # Leave tracking on.
            return
        # One more or one fewer read running.
        _tracking['count'] += 1 if on else -1
        # While any read runs, subprocess.Popen is the tracking class; otherwise the real class is put back.
        subprocess.Popen = TrackedPopen if _tracking['count'] > 0 else _real_popen


# End a program and everything it started. Parameter process: a Popen object. Side effects: sends SIGTERM and, if the
# process is still there half a second later, SIGKILL, to its whole process group.
def stop_group(process):
    """End a program and everything it started: its own process group."""
    # First ask politely (SIGTERM), then force (SIGKILL).
    for sig in (signal.SIGTERM, signal.SIGKILL):
        # Sending may fail if the group has gone.
        try:
            # os.killpg signals a whole process group; the group number equals the process ID because of start_new_session.
            os.killpg(process.pid, sig)
        # Already gone, or not permitted: nothing more can be done.
        except (ProcessLookupError, PermissionError, OSError):
            # No such group (or not permitted): there is nothing to signal, so stop sending signals.
            break
        # Wait a moment to see whether it ended.
        try:
            # Half a second is enough for a tool that obeys SIGTERM.
            process.wait(timeout=0.5)
            # It ended after this signal, so the stronger SIGKILL is not needed.
            break
        # Still running after half a second.
        except subprocess.TimeoutExpired:
            # Still running after SIGTERM: go round again and send SIGKILL.
            continue


# End every program this module started. No inputs. Called when the read is over or stopped. It may run inside a
# signal handler, so it never waits for the lock for ever.
def stop_all():
    # From now on no new program may start.
    _tracking['stopping'] = True
    # Try the lock for at most one second; acquire returns False on timeout.
    got = children_lock.acquire(timeout=1)   # never wait for ever: this runs inside a signal handler
    # Copy the list of programs.
    try:
        # list(children) is a snapshot, so the loop below is safe if the list changes.
        running = list(children)
    # Release the lock whatever happens.
    finally:
        # Only release a lock that was taken.
        if got:
            # Release it so other threads can use the list.
            children_lock.release()
    # Stop each program that is still running.
    for process in running:
        # poll() is None while a program is running.
        if process.poll() is None:
            # Stop the program and any children in its process group.
            stop_group(process)


# Run one program with a time limit and an output cap.
# Parameter argv: the command as a list. Parameter limit: seconds allowed. Parameter cap: most output bytes kept.
# Parameter env: a base environment or None. Parameter name: how the program is called in messages.
# Returns a ToolResult. Side effects: starts a process and two reader threads, and records it in children.
def run_tool(argv, limit=TOOL_LIMIT, cap=OUTPUT_CAP, env=None, name='The program'):
    """Run a program with a time limit and an output cap. Never raises for a program's own failure: the result says
    done, failed, timedOut or missing, and (for failed) what the program said."""
    # Start time, for the elapsed seconds.
    started = time.monotonic()
    # If a stop has begun during a tracked read, do not start the program.
    if _tracking['stopping'] and _tracking['count'] > 0:
        # The message says why.
        return ToolResult('failed', message=f'{name} was not started: the read has stopped.')
    # Starting the program may fail.
    try:
        # The real Popen class is used directly so this program is not recorded twice. A list of arguments (no shell) avoids
        # quoting problems; stdin is closed (DEVNULL) so a program that asks for input cannot hang; both outputs are pipes;
        # a new session makes it a process group of its own.
        process = _real_popen([str(a) for a in argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True, env=tool_env(env) if env is not None else tool_env())
    # The program is not installed.
    except FileNotFoundError:
        # Report missing, which is not an error the person caused.
        return ToolResult('missing', message=f'{name} was not found.')
    # Another start failure (permission, bad format).
    except OSError as error:
        # Say why, using the system's own wording.
        return ToolResult('failed', message=f'{name} could not start: {error.strerror or error}')
    # Record it so stop_all can end it.
    with children_lock:
        # Add the process to the tracked list.
        children.append(process)
    # chunks holds output blocks, errors holds error blocks, over is non-empty when the output cap was passed.
    chunks, errors, over = [], [], []

    # Read one pipe to its end, keeping at most size bytes. Parameter stream: the pipe. Parameter into: the list to add
    # blocks to. Parameter size: the cap. Parameter mark: True for standard output, where passing the cap ends the program.
    def drain(stream, into, size, mark):
        # Bytes seen so far.
        total = 0
        # A pipe may be closed under this thread.
        try:
            # Loop until the pipe ends.
            while True:
                # Read up to 64 KiB at a time.
                block = stream.read(65536)
                # Empty bytes mean the end of the pipe.
                if not block:
                    # End of the pipe: the reader is finished.
                    return
                # Add the block to the running total.
                total += len(block)
                # Over the cap.
                if total > size:
                    # Only standard output is policed in this way.
                    if mark:
                        # Note it for the caller.
                        over.append(True)
                        # Stop the program so it cannot fill memory.
                        stop_group(process)
                        # Standard output stops reading at the cap: the program has been told to stop.
                        return
                    # Standard error past its cap: keep reading but throw the bytes away, so the program never blocks on a
                    # full pipe (issue #440 A3).
                    continue
                # Keep the block.
                into.append(block)
        # The pipe was closed (during a stop) or is unreadable.
        except (OSError, ValueError):
            # Leave the reader quietly; there is nothing more to read.
            return

    # One reader thread per pipe, as daemon threads so they never keep the program alive.
    readers = [threading.Thread(target=drain, args=(process.stdout, chunks, cap, True), daemon=True),
               threading.Thread(target=drain, args=(process.stderr, errors, ERROR_CAP, False), daemon=True)]
    # Start both readers.
    for reader in readers:
        # Start the reader thread.
        reader.start()
    # Becomes True if the time limit passes.
    timed_out = False
    # try/except/finally: wait for the program, handle a timeout, and always tidy up.
    try:
        # Wait up to limit seconds for the program to end.
        process.wait(timeout=limit)
    # It did not end in time.
    except subprocess.TimeoutExpired:
        # Remember that the time limit ran out so the result can say so.
        timed_out = True
        # Stop the program and its children.
        stop_group(process)
    finally:
        # Give each reader up to two seconds to finish what is left in its pipe.
        for reader in readers:
            # join waits for the reader thread, at most two seconds.
            reader.join(timeout=2)
        # Take the program out of the list.
        with children_lock:
            # Only if it is still there (stop_all may have copied but not removed).
            if process in children:
                # Remove the finished program from the tracked list.
                children.remove(process)
        # Close both pipes to release file handles.
        for stream in (process.stdout, process.stderr):
            # Closing may fail.
            try:
                # Close the pipe.
                stream.close()
            # Ignore a pipe that cannot close.
            except OSError:
                # A pipe that will not close is released when the process object is cleaned up.
                pass
    # How long the program ran.
    seconds = time.monotonic() - started
    # Time limit passed.
    if timed_out:
        # A timed-out tool gives no output, only the note and how long it was allowed.
        return ToolResult('timedOut', seconds=seconds, message=f'{name} did not finish within {limit} s.')
    # The output cap was passed.
    if over:
        # Report it in whole megabytes.
        return ToolResult('failed', seconds=seconds, message=f'{name} printed more than {cap // (1024 * 1024)} MB, so it was stopped.')
    # The error text, decoded as UTF-8 with bad bytes replaced, without surrounding space.
    text = b''.join(errors).decode('utf-8', 'replace').strip()
    # Non-zero exit status.
    if process.returncode:
        # The last line of the error text (cut to 300 characters), or a statement of the exit status if there was none.
        last = (text.splitlines() or [f'It stopped with status {process.returncode}.'])[-1][:300]
        # Failed, but keep the output and error text for the caller.
        return ToolResult('failed', b''.join(chunks), text, seconds, f'{name}: {last}')
    # Success: the output bytes, the error text, how long it took.
    return ToolResult('done', b''.join(chunks), text, seconds)


# Parse the JSON output of a tool. Parameter result: a ToolResult. Parameter name: the tool's name for messages.
# Returns (dict, result) on success or (None, a ToolResult saying why) on failure. Never raises.
def parse_json(result, name):
    """The parsed JSON of a finished tool, or (None, a result that says why not)."""
    # A tool that did not finish gives nothing to parse.
    if result.state != 'done':
        # Return no data and the result that explains why.
        return None, result
    # Parsing can fail.
    try:
        # Decode as UTF-8 with replacement for bad bytes, then parse.
        value = json.loads(result.out.decode('utf-8', 'replace'))
    # Bad JSON, or JSON nested so deeply that Python gives up (RecursionError).
    except (ValueError, RecursionError):
        # Say it could not be read.
        return None, ToolResult('failed', seconds=result.seconds, message=f'{name} gave output that could not be read.')
    # A top-level list or number is not what the tools give.
    if not isinstance(value, dict):
        # Say it was in an unexpected form.
        return None, ToolResult('failed', seconds=result.seconds, message=f'{name} gave output in an unexpected form.')
    # Success: the parsed dict and the unchanged result.
    return value, result


# ----------------------------------------------------------------------------------------------------------------
# The cache
# ----------------------------------------------------------------------------------------------------------------
# Make the cache key for a file: a SHA-256 of what identifies the file's content and the tools that read it.
# Parameter path: the file. Parameter status: its os.stat result. Parameter versions: dict of tool name to version.
# Parameter build: the app's build number. Returns the key as a 64-character hex string.
# The key changes if the file's path, size, modified time, inode or device changes, or the schema, the build or any
# tool version changes, so a stale result is never reused.
def identity(path, status, versions, build):
    # The ingredients, one per line; st_mtime_ns is the modified time in nanoseconds.
    parts = [os.path.realpath(path), str(status.st_size), str(status.st_mtime_ns), str(status.st_ino), str(status.st_dev),
             str(properties_model.SCHEMA), str(build)] + [f'{k}={versions[k]}' for k in sorted(versions)]
    # Join them with newlines and hash; errors='replace' stops an odd file name from raising an error.
    return hashlib.sha256('\n'.join(parts).encode('utf-8', 'replace')).hexdigest()


# Read a cached result. Parameter folder: the cache folder. Parameter key: the file key. Returns the model dict, or None
# if there is none, it is too big, unreadable, or from another schema.
def cached(folder, key):
    # The cache file for this key.
    path = Path(folder) / f'{key}.json'
    # Reading may fail.
    try:
        # Open for reading bytes.
        with open(path, 'rb') as handle:
            # Refuse a file over 64 MiB (checked on the open file so it cannot change in between).
            if os.fstat(handle.fileno()).st_size > 64 * 1024 * 1024:
                # A cache file this large is not read; treat as no cached result.
                return None
            # Parse the JSON.
            data = json.loads(handle.read().decode('utf-8'))
        # Touch the file's times so pruning treats it as recently used.
        os.utime(path, None)
    # Missing, unreadable, bad JSON or too deeply nested.
    except (OSError, ValueError, RecursionError):
        # Any problem reading or parsing means there is no cached result.
        return None
    # Only a dict with the current schema number is used.
    return data if isinstance(data, dict) and data.get('schema') == properties_model.SCHEMA else None


# Remove the least recently used cache files until the folder is within its bounds.
# Parameter folder: the cache folder. Parameter entries: most files kept. Parameter size: most bytes kept. Parameter
# keep: paths that must not be removed (this run's own revision files). Returns how many files were removed.
def prune(folder, entries=CACHE_ENTRIES, size=CACHE_BYTES, keep=()):
    """Remove the least recently used cache files until the folder is within its bounds. Only our own `<64 hex>.json` files
    and old run files are touched, one at a time (never a folder)."""
    # Listing may fail.
    try:
        # List (modified time, size, path) of each .json file that is a real file, not a link.
        listing = [(entry.stat().st_mtime, entry.stat().st_size, entry.path) for entry in os.scandir(folder)
                   if entry.is_file(follow_symlinks=False) and entry.name.endswith('.json')]
    # Cannot list: nothing removed.
    except OSError:
        # Nothing could be listed, so nothing is removed.
        return 0
    # Current time, to judge age.
    now = time.time()
    # Count of removed files.
    removed = 0
    # Go through a copy of the list, because items are taken out of it inside the loop.
    for modified, _, path in list(listing):
        # The file name alone.
        name = os.path.basename(path)
        # Old run files (named run-...) from earlier runs are removed after a day (86400 seconds), unless this run needs them.
        if name.startswith('run-') and now - modified > 86400 and path not in keep:
            # Removal may fail.
            try:
                # Delete the file (a single file; never a folder).
                os.unlink(path)
                # Count the deleted file.
                removed += 1
            # Could not delete.
            except OSError:
                # A file that cannot be removed is left in place and is met again on the next prune.
                pass
            # Take it out of the list either way.
            listing.remove((modified, _, path))
    # Cache entries are the files whose names are 64 hex characters plus .json (69 characters), sorted oldest first because
    # the first tuple item is the modified time; files to keep are left out.
    entries_only = sorted((item for item in listing if len(os.path.basename(item[2])) == 69 and item[2] not in keep))
    # Total bytes of the cache entries.
    total = sum(item[1] for item in entries_only)
    # While there are too many files or too many bytes, remove the oldest.
    while entries_only and (len(entries_only) > entries or total > size):
        # Take the oldest.
        modified, length, path = entries_only.pop(0)
        # Removal may fail.
        try:
            # Delete the file.
            os.unlink(path)
            # Count it.
            removed += 1
        # Could not delete.
        except OSError:
            # Same as above: the file stays and the byte total is reduced anyway, so the loop cannot run for ever.
            pass
        # Reduce the total by its size.
        total -= length
    # How many files were deleted.
    return removed


# Write a JSON file safely. Parameter folder: where to put it. Parameter name: the file name. Parameter data: the
# value. Returns the path. Raises OSError if it cannot be written. Writes a temporary file then renames it, so a reader
# never sees a half-written file.
def write_json(folder, name, data):
    """Write atomically and return the path. The folder is made if needed (one level; never recursive removal)."""
    # Accept a text path or a Path.
    folder = Path(folder)
    # Make the folder (and parents) if it is missing.
    folder.mkdir(parents=True, exist_ok=True)
    # The full path of the file to write.
    final = folder / name
    # Make a unique temporary file in the same folder (so the rename stays on one disk); mkstemp returns an open handle and
    # its path.
    handle, temporary = tempfile.mkstemp(prefix='.writing-', suffix='.tmp', dir=folder)
    # Make sure the temporary file is removed on any failure.
    try:
        # os.fdopen wraps the handle as a text file; the with-statement closes it.
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            # ensure_ascii=False keeps real characters; allow_nan=False refuses NaN values, which are not valid JSON.
            json.dump(data, out, ensure_ascii=False, allow_nan=False)
        # Atomically put the finished file in place.
        os.replace(temporary, final)
    # Any error, including a stop request.
    except BaseException:
        # Removing the temporary file may fail.
        try:
            # Remove it.
            os.unlink(temporary)
        # Could not remove.
        except OSError:
            # Nothing more can be done about the temporary file; the original error is raised next.
            pass
        # Re-raise the original error so the caller still sees why writing failed.
        raise
    # The caller gets the path of the finished file.
    return final


# ----------------------------------------------------------------------------------------------------------------
# One read
# ----------------------------------------------------------------------------------------------------------------
# Check that a path names a regular file we may read. Parameter path: the path. Returns its os.stat result. Raises
# ValueError with a plain sentence if it is not absolute, starts with a hyphen (which a tool could read as an option),
# cannot be read, or is not a regular file.
def regular_file(path):
    """The file's status, or a plain reason it cannot be read: only regular files, never folders, devices or pipes."""
    # Work with text.
    text = str(path)
    # Refuse a relative path, or one starting with - (which a program could take as an option).
    if not os.path.isabs(text) or text.startswith('-'):
        # Plain message for the person.
        raise ValueError('Give the full path of a file.')
    # Reading the status may fail.
    try:
        # os.stat follows links, so a link to a regular file is accepted.
        status = os.stat(text)
    # Missing, no permission, etc.
    except OSError as error:
        # Use the system's own words; 'from None' hides the technical traceback.
        raise ValueError(f'The file cannot be read: {error.strerror or error}') from None
    # Only regular files: folders, devices and pipes could hang or be endless.
    if not stat.S_ISREG(status.st_mode):
        # Plain message.
        raise ValueError('Choose a regular media file, not a folder or a device.')
    # The caller uses the status for the cache key and the file facts.
    return status


# Join the results of our own checks. Parameter parts: a list of dicts (each may have file, streams, chapters). Returns
# one dict with those three keys; entries that are not dicts are ignored.
def merge_ours(parts):
    """What our checks found, joined: {'file': {...}, 'streams': {index: {...}}, 'chapters': [...]}."""
    # Start with empty parts.
    result = {'file': {}, 'streams': {}, 'chapters': []}
    # Take each result.
    for part in parts:
        # Ignore a check that returned nothing useful.
        if not isinstance(part, dict):
            # Skip it.
            continue
        # Merge file-level facts (later checks win on the same key).
        result['file'].update(part.get('file') or {})
        # Merge the facts for each stream, keyed by the stream number as text.
        for index, facts in (part.get('streams') or {}).items():
            # setdefault creates the stream's dict if needed, then update adds the facts.
            result['streams'].setdefault(str(index), {}).update(facts)
        # Chapters are joined in order.
        result['chapters'].extend(part.get('chapters') or [])
    # The combined result.
    return result


# Read one file and publish revisions. Parameter path: the file. Parameter plan: see the docstring. Parameter publish:
# called with the path of each revision file. Parameter say: called with progress sentences. Parameter limits: optional
# overrides with keys tool, overall and cap. Returns the last model. Raises ValueError (from regular_file) for a bad path.
def read_properties(path, plan, publish, say=lambda text: None, limits=None):
    """Read one file and publish revisions. `plan` is what the caller found (see remux_helper.properties_plan):
    ffprobe, mediainfo, mediainfo_text, mediainfo_full (argv lists or None when the program is not installed), versions,
    after_ffprobe (function of the parsed JSON), make_checks (function of the parsed FFprobe JSON giving
    [(name, function, limit)]), cache (folder or None), build. Returns the last model."""
    # No limits given means an empty dict.
    limits = limits or {}
    # Per-program time limit.
    tool_limit = limits.get('tool', TOOL_LIMIT)
    # Overall time limit.
    overall = limits.get('overall', OVERALL_LIMIT)
    # Output cap.
    cap = limits.get('cap', OUTPUT_CAP)
    # The clock starts here.
    started = time.monotonic()
    # Check the path is a readable regular file before anything starts.
    status = regular_file(path)
    # Switch on tracking so every program started during the read can be stopped.
    track_programs(True)
    # try/finally so tracking is switched off whatever happens.
    try:
        # Do the read.
        return _read(path, plan, publish, say, limits, started, status, tool_limit, overall, cap)
    finally:
        # Tracking off (unless this is the worker, where it stays on).
        track_programs(False)


# The work of read_properties: run the tools, publish revision 1, run our checks, publish revision 2, cache a complete
# result. The parameters are those that read_properties worked out. Returns the last model.
def _read(path, plan, publish, say, limits, started, status, tool_limit, overall, cap):
    # The tool versions, as a copy.
    versions = dict(plan.get('versions') or {})
    # The cache key for this file and these tools.
    key = identity(path, status, versions, plan.get('build', ''))
    # The cache folder, or None.
    folder = plan.get('cache')
    # Facts about the file that are always known.
    file_facts = {'name': os.path.basename(str(path)), 'path': str(path), 'size': status.st_size,
                  # The modified time is formatted in local time as year-month-dayThour:minute:second.
                  'modified': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(status.st_mtime)),
                  'device': status.st_dev, 'inode': status.st_ino}
    # The time of this read.
    now = time.strftime('%Y-%m-%dT%H:%M:%S')
    # Every revision file written, so pruning does not remove them.
    revision_files = []

    # Write a model to a file and tell the caller its path.
    def emit(model):
        # Our file facts are added; anything the model already has wins.
        model['file'] = {**file_facts, **(model.get('file') or {})}
        # Record when it was read.
        model['readAt'] = now
        # Use the cache folder, or a MeedyaProperties folder in the system temporary folder.
        target = Path(folder) if folder else Path(tempfile.gettempdir()) / 'MeedyaProperties'
        # The name carries the process ID and revision number.
        written = write_json(target, f'run-{os.getpid()}-{model["revision"]}.json', model)
        # Remember the file so it can be removed later.
        revision_files.append(written)
        # Hand its path to the caller (see D-150: one short line, not the data).
        publish(str(written))

    # Is there a cache folder?
    if folder:
        # Look for a result for this exact file and tools.
        hit = cached(folder, key)
        # Found.
        if hit:
            # A cached model counts as the final revision.
            hit['revision'] = 2
            # Mark that it came from the cache.
            hit['cached'] = True
            # Publish the cached model as it is.
            emit(hit)
            # Done: no tool needs to run.
            return hit
    # Name the future for each tool (None when it is not installed).
    jobs = {}
    # Run up to four tools at once; the with-statement waits for them to finish.
    with ThreadPoolExecutor(max_workers=4) as pool:
        # The four tools: FFprobe, MediaInfo JSON, MediaInfo text and MediaInfo full text.
        for name, argv in (('ffprobe', plan.get('ffprobe')), ('mediainfo', plan.get('mediainfo')),
                           ('mediainfoText', plan.get('mediainfo_text')), ('mediainfoFullText', plan.get('mediainfo_full'))):
            # Only if the plan has a command for it.
            if argv:
                # Start it on the pool.
                jobs[name] = pool.submit(run_tool, argv, tool_limit, cap, None,
                                         'FFprobe' if name == 'ffprobe' else 'MediaInfo')
            # The program is not installed.
            else:
                # No future for this tool: the result will be empty.
                jobs[name] = None
        # Results of the two JSON tools.
        results = {}
        # The two tools the first model needs.
        for name in ('ffprobe', 'mediainfo'):
            # The future for this tool.
            future = jobs[name]
            # Wait for the tool; a tool the plan did not offer is reported as missing.
            results[name] = future.result() if future else ToolResult('missing')
            # Tell the caller how it went.
            say(f'{"FFprobe" if name == "ffprobe" else "MediaInfo"}: {results[name].state}')
        # The FFprobe text exactly as printed, kept for the raw view.
        ffprobe_text = (results['ffprobe'].out.decode('utf-8', 'replace')
                        if results['ffprobe'].state == 'done' else '')   # exactly as FFprobe printed it
        # Parsed JSON for each tool.
        parsed = {}
        # Parse each, replacing the result with an explanation if it failed.
        for name, label in (('ffprobe', 'FFprobe'), ('mediainfo', 'MediaInfo')):
            # Parse it.
            parsed[name], results[name] = parse_json(results[name], label)
        # A hook that restores facts FFprobe cannot see on its own.
        if parsed['ffprobe'] is not None and plan.get('after_ffprobe'):
            # It must not break the read.
            try:
                # Apply the hook.
                parsed['ffprobe'] = plan['after_ffprobe'](parsed['ffprobe'])
            # The restoration is a bonus; the plain FFprobe output stands.
            except Exception:  # noqa: BLE001 - the restoration is a bonus; the plain FFprobe output stands
                # On any failure the plain FFprobe output is used unchanged.
                pass
        # The two text outputs.
        texts = {}
        # Each of the two text tools.
        for name in ('mediainfoText', 'mediainfoFullText'):
            # The future, or None.
            future = jobs[name]
            # Wait for it.
            result = future.result() if future else None
            # Decode it when the program finished well, otherwise empty text.
            texts[name] = result.out.decode('utf-8', 'replace') if result is not None and result.state == 'done' else ''

    # Build the state table of every source, with ours either running or finished.
    def states_now(ours_state=None):
        # The table.
        states = {}
        # FFprobe and MediaInfo.
        for name in ('ffprobe', 'mediainfo'):
            # Result for this tool.
            result = results[name]
            # State, time taken, message and version.
            states[name] = {'state': result.state, 'seconds': result.seconds, 'message': result.message,
                            'version': versions.get(name, '')}
        # Our checks start as 'running' until they finish.
        states['ours'] = ours_state or {'state': 'running', 'seconds': None, 'message': '', 'version': ''}
        # Hand back the table.
        return states

    # The raw text outputs for the Raw view.
    raw = {'mediainfoText': texts['mediainfoText'], 'mediainfoFullText': texts['mediainfoFullText'],
           'ffprobeText': ffprobe_text}
    # Build and publish revision 1: from the two JSON outputs alone.
    model = properties_model.build_model(file=file_facts, ffprobe=parsed['ffprobe'], mediainfo=parsed['mediainfo'],
                                         states=states_now(), raw=raw, now=now, revision=1)
    # Publish revision 1 now, so the Properties tab shows tool results before our own checks finish.
    emit(model)
    # If neither tool gave anything there is nothing to check, so end here with revision 1.
    if parsed['ffprobe'] is None and parsed['mediainfo'] is None:
        # Neither tool gave anything: our checks have nothing to work from, so revision 1 is the last.
        return model
    # Our own checks, in parallel, each with its own limit, and one limit for all of them together.
    # The list of (name, function, limit) checks.
    checks = []
    # Only with FFprobe output and a hook.
    if plan.get('make_checks') and parsed['ffprobe'] is not None:
        # The hook may fail.
        try:
            # Ask the plan for the checks.
            checks = list(plan['make_checks'](parsed['ffprobe'], parsed['mediainfo']))
        # A failing hook just means no checks.
        except Exception:  # noqa: BLE001
            # No checks.
            checks = []
    # parts: results of our checks; notes: problems for the person; finished: count done; state: the overall state.
    parts, notes, finished, state = [], [], 0, 'done'
    # When our checks started.
    ours_started = time.monotonic()
    # One thread per check (at least one thread).
    pool = ThreadPoolExecutor(max_workers=max(len(checks), 1))
    # try/finally so the pool is always closed and tools stopped.
    try:
        # Start every check at once; _timed just runs the function.
        futures = [(check[0], check[2], pool.submit(_timed, check[1]), check[3] if len(check) > 3 else {}) for check in checks]
        # The latest time to wait for all checks together.
        deadline = started + overall
        # Wait for each in turn.
        for name, limit, future, options in futures:
            # A long check may name itself in the status line, so the view does not look frozen while it runs.
            if options.get('status'):
                say(options['status'])
            # A check that reads a network or cloud file has its own clock: it may run to its own limit even when that is longer
            # than the overall time, and no other check is made to wait for it (D-298).
            end = max(deadline, started + limit) if options.get('own_clock') else deadline
            # Wait at most the check's own limit or what is left of the overall time, but not less than 0.05 s.
            wait = max(min(limit, end - time.monotonic()), 0.05)
            # A check may time out or fail.
            try:
                # future.result(timeout=...) waits for the check's answer, raising FutureTimeout when the time is up.
                parts.append(future.result(timeout=wait))
                # Count the check that answered in time.
                finished += 1
            # Did not finish in time.
            except FutureTimeout:
                # Record it.
                state = 'timedOut'
                # Name it in the notice.
                notes.append(options.get('notice') or f'Our {name} check did not finish within {int(limit)} s.')
            # One check failing never stops the others.
            except Exception as error:  # noqa: BLE001 - one check failing never stops the others
                # A timeout already recorded keeps its state.
                if state == 'done':
                    # Record the failure.
                    state = 'failed'
                # Name the failed check in the notice, cutting the message to 200 characters.
                notes.append(f'Our {name} check failed: {str(error)[:200]}')
            # Tell the caller how many checks have finished so far.
            say(f'our checks {finished} of {len(checks)}')
    # Always runs.
    finally:
        # Do not wait for checks still running, and cancel those not yet started (cancel_futures needs Python 3.9).
        pool.shutdown(wait=False, cancel_futures=True)
        # End any program a check started and left running.
        stop_all()
    # The state of our checks, with the notes joined in one sentence.
    ours_state = {'state': state, 'seconds': time.monotonic() - ours_started, 'message': ' '.join(notes),
                  'version': versions.get('ours', '')}
    # If there were no checks at all, the state is 'notRun' rather than 'done'.
    if not checks:
        # Record that nothing was run.
        ours_state['state'] = 'notRun'
    # Build and publish revision 2: all of it, with our checks.
    final = properties_model.build_model(file=file_facts, ffprobe=parsed['ffprobe'], mediainfo=parsed['mediainfo'],
                                         ours=merge_ours(parts), states=states_now(ours_state), raw=raw, now=now, revision=2)
    # Publish revision 2, which adds our checks and the final states.
    emit(final)
    # Complete means both tools finished well and every check finished.
    complete = all(results[n].state == 'done' for n in ('ffprobe', 'mediainfo')) and state == 'done'
    # Only a complete result is cached; a failed or timed-out source is tried again next time.
    if folder and complete:
        # Caching is best effort.
        try:
            # Save the complete result under its key, written atomically.
            write_json(folder, f'{key}.json', final)
            # Remove old cache files, but never this run's revision files.
            prune(folder, keep=[str(p) for p in revision_files])
        # A cache problem never spoils the read.
        except (OSError, ValueError):
            # A cache that cannot be written only means the next read is slower.
            pass
    # The caller gets the final model.
    return final



# Run a function with no arguments and return its result; it exists so the pool has a named function to submit, which
# makes the checks easier to follow in a traceback.
def _timed(function):
    # Run the function and return what it gives.
    return function()
