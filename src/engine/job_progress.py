# Progress of a long job: one percentage that never goes back, the step in words, and movement inside long steps.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A job is a list of steps, each weighted by the bytes it is expected to read or write (D-146, #310).

The worker prints MEEDYA_PROGRESS=<fraction of the whole job> and MEEDYA_STEP=<json> with the step in words, its
kind ('read' or 'write'), how far it is (null where it cannot be told), the bytes left in it and the later steps,
so that the app can estimate the time left. Movement inside a step comes from what the step itself reports (inner),
from the packets read (read) and from the growth of the folder or file it writes (watch). The whole fraction only
ever goes forward and stays below 1: only the job itself says 1, when it has succeeded.

How it fits: the join, remux and music-tag workers call begin()/step()/end() (or the writing() helper) from this
module; the Swift app reads the MEEDYA_PROGRESS, MEEDYA_STEP and MEEDYA_BEAT lines from the worker's output (see
ProgressEstimate.swift) to draw the bar and estimate the time left. check_steps.py hooks into the same tracker so
that each named check also appears in the Run Log. There is one tracker per process, held in the module variable
current; every module-level helper below is a no-op when no job has begun, so library code can report progress
without caring whether it was started by the app or by a test.
"""
# contextmanager turns the writing() generator below into a with-statement helper
# (https://docs.python.org/3/library/contextlib.html).
from contextlib import contextmanager
# json writes the MEEDYA_STEP= line the app parses (https://docs.python.org/3/library/json.html).
import json
# os: file sizes, folder listing and the process id (https://docs.python.org/3/library/os.html).
import os
# stat tells a folder from a file in os.lstat results (https://docs.python.org/3/library/stat.html).
import stat
# threading: the lock that guards the tracker and the one watcher thread (https://docs.python.org/3/library/threading.html).
import threading
# time.monotonic is a clock that never goes backwards, so the print throttle is safe (https://docs.python.org/3/library/time.html).
import time

# check_steps reports each named check of a join to the tracker (#405); the caller of check_steps.begin passes this module's inner() as its fraction function.
import check_steps

# Progress is printed at most this often (seconds), except when the step changes.
EVERY = 0.5
# The whole job's fraction never goes above this: only the job itself, on success, says 1.
CEILING = 0.99
# A step's own measure never claims it is finished; the next step does.
STEP_CEILING = 0.98

# The tracker of the running job; None until begin() is called and again after end().
current = None


def size_of(path):
    """The bytes a file, or everything in a folder, holds now. A missing place holds none.

    Used to size the source before a job and to measure how much a step has written so far. Reads only file
    metadata; never raises (any OSError, such as a file vanishing mid-walk, counts as zero bytes)."""
    try:
        # lstat describes the link itself rather than what it points at, so a symbolic link cannot send the walk elsewhere.
        info = os.lstat(path)
        # A link is counted as the link, never followed.
        # S_ISDIR is true for a real folder (not for a link to one, because lstat was used).
        if stat.S_ISDIR(info.st_mode):
            # Sum the sizes of the folder's entries, recursing through size_of; a generator expression avoids building a list.
            return sum(size_of(entry.path) for entry in os.scandir(path))
        # A plain file (or link): its own size in bytes.
        return info.st_size
    # The path cannot be read (missing, unreadable or removed while walking).
    except OSError:
        # Missing, unreadable or removed while walking: nothing counted, and the progress code carries on.
        return 0


class Tracker:
    """The state of one running job: the planned steps, the step now, and the monotonic whole-job fraction.

    All public methods take self.lock (a re-entrant lock) because the worker's own thread, the watcher thread
    and the check_steps helper thread all report here. Output goes through self.say, so a test can capture it."""

    def __init__(self, plan=(), say=None, clock=time.monotonic):
        """plan is [(key, words, kind, bytes)] in the order expected.

        say is the function that prints one line (default: print with flush so the app sees it at once); clock
        returns seconds and can be replaced in tests to control the print throttle."""
        # Keep each planned step but force its size to at least 1 byte, so no step has zero weight and divides by zero later.
        self.plan = [(key, words, kind, max(int(size), 1)) for key, words, kind, size in plan]
        # Where lines go: the caller's function, or print with flush=True so the pipe to the app is not buffered.
        self.say = say or (lambda line: print(line, flush=True))
        # The time source used to throttle printing.
        self.clock = clock
        # RLock lets a method that holds the lock call another that takes it again (step calls _emit, for example).
        self.lock = threading.RLock()
        # Total weight of the job in bytes; "or 1" keeps it non-zero for an empty plan.
        self.total = sum(item[3] for item in self.plan) or 1
        # Bytes of all steps that have already finished.
        self.done = 0
        # The highest whole-job fraction reported so far; it only ever goes up.
        self.fraction = 0.0
        # The step running: (words, kind, expected bytes), or None between steps.
        self.step_now = None
        # Bytes read in the current step (reported by read()).
        self.read_bytes = 0
        # Bytes the current step has written so far, from the watched place.
        self.written = 0
        # How far the step says it is, 0 to 1, when it reports its own progress (inner()).
        self.inner_value = None
        # (measure function, size at the start) for the place the step writes to, or None.
        self.watched = None
        # Clock reading of the last printed line, used by the EVERY throttle.
        self.printed = 0.0
        # Set to stop the watcher thread when the job closes.
        self.stop = threading.Event()
        # The watcher thread, started with the first step.
        self.thread = None
        # The check_steps step running for the current step, if the checks report here.
        self.check = None

    def step(self, key, words=None, kind=None, size=None, watch=None):
        """Begin a step. A planned step is named by its key; another is added, with the words and size given.

        Finishes the step before it (adding its weight to done), prints the new step at once, and starts the
        watcher thread on the first call. watch is a path or a function returning the bytes the step's output
        holds now; without it the step only moves through inner() and read()."""
        # The check of the step before ends, and the next begins, outside this tracker's lock: the check's helper thread
        # takes its own lock and then this one, so taking them the other way round could deadlock.
        # Swap the old check out and clear the slot in one statement, then close the old one (outside the lock).
        finished, self.check = self.check, None
        # Close the old check outside the lock, so a slow close cannot hold up other work.
        check_steps.finish(finished)
        # Hold the lock while the step table changes, so the watcher thread never sees a half-changed step.
        with self.lock:
            # Move the previous step's weight into done and clear its state.
            self._finish_step()
            # Look for this key in the plan; next() with a default of None gives the first match or None.
            found = next((item for item in self.plan if item[0] == key), None)
            # A planned step with this key exists.
            if found:
                # Remove it from the waiting list so it is not listed again as a "later" step.
                self.plan.remove(found)
                # Unpack the plan entry; the key is already known so it is discarded with _.
                _, planned_words, planned_kind, planned_size = found
                # Words and kind given now win; otherwise the planned ones are used.
                words, kind = words or planned_words, kind or planned_kind
                # The size given now replaces the plan's estimate, never below 1 byte.
                expected = max(int(size or planned_size), 1)
                # Correct the job's total by the difference between the new and the planned weight.
                self.total += expected - planned_size
            else:
                # A step that was not planned, such as the join made again.
                # Its weight is the size given, or 1 byte when none is known.
                expected = max(int(size or 1), 1)
                # An unplanned step adds to the total, so the earlier fraction can only shrink, and the shown fraction is held by max() in _emit.
                self.total += expected
            # Record the running step: its words (or the key as text), its kind (default 'write') and its weight.
            self.step_now = (words or str(key), kind or 'write', expected)
            # A new step starts with nothing read, written or self-reported.
            self.read_bytes, self.written, self.inner_value = 0, 0, None
            # watch is a path, or a function that says how many bytes the step's files hold now.
            # Choose the measuring function: a callable as given, a path wrapped in a lambda, or None for no watching.
            measure = watch if callable(watch) else (lambda: size_of(watch)) if watch else None
            # Remember the function with its reading at the start, so later samples show only what this step added.
            self.watched = (measure, measure()) if measure else None
            # Print the new step at once (always=True skips the throttle).
            self._emit(True)
            # Copy words and weight out for use after the lock is released.
            words_now, size_now = self.step_now[0], self.step_now[2]
        # Start the watcher thread (a no-op after the first step).
        self._start_watching()
        # A join's steps are named checks too when the checks report to this tracker (#405): the Run Log gets a line at
        # the start and end of each with its time, and a step that reads or writes silently still moves its bar.
        # The check_steps reporter in use now, if any.
        reporter = check_steps.current
        # reporter.fraction is compared with the module-level function `inner` (identity), not with this tracker's
        # bound method self.inner: a bound method is a new object on each access, so this is true only when check_steps
        # was given the module-level `inner`, which is what the caller of check_steps.begin does. Tests pin that
        # behaviour; an explicit flag would be tidier but needs a change in check_steps as well (left for a later pass).
        if reporter is not None and reporter.fraction is inner:
            # Start a named check covering the whole step (0 to 1 of its weight) and keep it to end at the next step.
            self.check = check_steps.start(words_now, 0.0, 1.0, size_now)

    def overall(self, value):
        """A part reports the whole job's fraction (its own scale): it only ever raises the whole."""
        # Lock so the update cannot interleave with the watcher thread.
        with self.lock:
            # Clamp the value to CEILING, convert to float, and never lower the fraction already reached.
            self.fraction = max(self.fraction, min(float(value), CEILING))
            # Print at once: a part's own report is rare and worth showing.
            self._emit(True)

    def inner(self, value):
        """How far the step is by its own account, from 0 to 1."""
        # Lock for the same reason as in overall().
        with self.lock:
            # Keep the largest value seen (None counts as 0.0) and clamp at 1, so the step's bar never goes back.
            self.inner_value = max(self.inner_value or 0.0, min(float(value), 1.0))
            # Print only if the throttle allows.
            self._emit()

    def read(self, count):
        """Add count bytes to what the current step has read; ignored between steps."""
        # Lock because packets are counted on the worker thread while the watcher samples.
        with self.lock:
            # Between steps there is nothing to count against.
            if self.step_now:
                # Accumulate the bytes read in this step.
                self.read_bytes += count
                # Print only if the throttle allows.
                self._emit()

    def sample(self):
        """Measure what the watched place has gained."""
        # Called by the watcher thread about once a second; locked against the worker.
        with self.lock:
            # Nothing to sample when the step has no watched place.
            if self.watched:
                # The measuring function and the size it gave when the step began.
                measure, start = self.watched
                # Growth since the start; max() keeps it from going back if the place shrinks (for example a temporary file replaced).
                self.written = max(self.written, measure() - start)
                # Print only if the throttle allows.
                self._emit()

    def _measure(self):
        """How far the current step is, 0 to STEP_CEILING, or None when nothing can be told yet."""
        # No step running: no measure.
        if not self.step_now:
            # No measure yet.
            return None
        # The step's own report beats the byte counts; capped below 1 because the next step finishes it.
        if self.inner_value is not None:
            # The step's own 0-to-1 position, never reaching 1.
            return min(self.inner_value, STEP_CEILING)
        # Otherwise bytes read plus bytes written, as a share of the step's expected weight.
        moved = self.read_bytes + self.written
        # None while nothing has moved, so the app shows an unknown (not 0 percent) position.
        return min(moved / self.step_now[2], STEP_CEILING) if moved else None

    def _finish_step(self):
        """Count the running step as done and clear its state. Caller holds the lock."""
        # Only if a step is running.
        if self.step_now:
            # Add the step's whole weight (the third item) to the finished bytes, however far it got.
            self.done += self.step_now[2]
            # No step is running now.
            self.step_now = None
        # The watched place belongs to the step that ended.
        self.watched = None

    def _emit(self, always=False):
        """Raise the whole fraction and print the lines for the app, at most every EVERY seconds unless always.

        Prints MEEDYA_STEP=<json> (when a step is running) and then MEEDYA_PROGRESS=<fraction>. Caller holds the lock."""
        # How far the current step is, or None.
        measured = self._measure()
        # Bytes of weight the current step has covered so far (0 when no step is running).
        within = (measured or 0.0) * (self.step_now[2] if self.step_now else 0)
        # Whole fraction = (finished steps + part of this one) / total, capped, and never lower than before.
        self.fraction = max(self.fraction, min((self.done + within) / max(self.total, 1), CEILING))
        # The time of this call, from the injected clock.
        now = self.clock()
        # Too soon after the last print and not forced: stay quiet to avoid flooding the app.
        if not always and now - self.printed < EVERY:
            # Print nothing now.
            return
        # Remember when we printed, for the throttle.
        self.printed = now
        # Only a running step has a step line.
        if self.step_now:
            # Unpack the step: its words, 'read' or 'write', and its weight.
            words, kind, expected = self.step_now
            # One JSON object on one line; the app parses it to show the step and to estimate the time left.
            # 'inner' is null when unknown, 'bytes' the step's weight, 'left' what remains of it, and 'later' the steps still waiting.
            self.say('MEEDYA_STEP=' + json.dumps({
                'step': words, 'kind': kind, 'inner': None if measured is None else round(measured, 4),
                'bytes': expected, 'left': int(expected * (1 - (measured or 0.0))),
                'later': [{'kind': item[2], 'bytes': item[3]} for item in self.plan]}))
        # The whole-job line, to three decimals (for example 0.417).
        self.say(f'MEEDYA_PROGRESS={self.fraction:.3f}')

    def _start_watching(self):
        """One light thread: it measures what is being written and, every two seconds, says the worker is alive, so
        that a long silent step (a check, hashing, re-compression) still shows the job has not hung."""
        # Already running: one thread serves the whole job.
        if self.thread:
            # Do not start a second thread.
            return

        # The thread's body, defined here so it can use self.
        def watching():
            # Counts one-second ticks to send a heartbeat every second tick.
            beats = 0
            # Event.wait(1.0) sleeps up to a second and returns True as soon as close() sets the event, which ends the loop.
            while not self.stop.wait(1.0):
                # Measure the written bytes and maybe print.
                self.sample()
                # One more tick.
                beats += 1
                # Every second tick (two seconds), send a heartbeat line the app uses to know the worker is alive.
                if beats % 2 == 0:
                    # Send the heartbeat line.
                    self.say('MEEDYA_BEAT=1')

        # daemon=True so a forgotten tracker can never keep the process alive at exit.
        self.thread = threading.Thread(target=watching, daemon=True)
        # Start it now.
        self.thread.start()

    def close(self):
        """End the last step's check quietly, stop the watcher thread and wait for it (at most 5 seconds)."""
        # The last step's check ends with the job.
        # Swap the check out, then close it (quiet=True: no Run Log line, the job end says it).
        finished, self.check = self.check, None
        # Close the check without a Run Log line.
        check_steps.finish(finished, quiet=True)
        # Wake the watcher so it leaves its loop at once.
        self.stop.set()
        # Wait for it, but never hang the job's end on it.
        if self.thread:
            # Wait for the thread to finish, at most five seconds.
            self.thread.join(timeout=5)


# The tracker of the running job. Every call below does nothing when there is none.
def begin(plan=()):
    """Start a new job tracker with the planned steps [(key, words, kind, bytes)] and return it.

    Any tracker still running is ended first, so a second begin() never leaves a watcher thread behind."""
    # Rebind the module variable, not a local.
    global current
    # Close any previous tracker.
    end()
    # Create the tracker; its output goes to standard output.
    current = Tracker(plan)
    # Hand the new tracker to the caller.
    return current


def end():
    """Stop the running tracker (if any) and clear it. Safe to call twice."""
    # Rebind the module variable, not a local.
    global current
    # Nothing to do when no job is tracked.
    if current:
        # Stop the watcher thread and end the last check.
        current.close()
        # Forget the tracker so the module-level helpers become no-ops again.
        current = None


def checks_done():
    """The step running is over and its check is logged with its time, before the job says 100 percent."""
    # Only when a job is tracked.
    if current:
        # Swap the check out of the tracker and close it (with its Run Log line, unlike close()).
        finished, current.check = current.check, None
        # Close the check, with its Run Log line.
        check_steps.finish(finished)


def step(*args, **named):
    """Begin a step on the running tracker (see Tracker.step); does nothing when no job is tracked."""
    # Pass every argument through unchanged.
    if current:
        # Forward the call to the tracker.
        current.step(*args, **named)


def inner(value):
    """True when a tracker took it."""
    # Report the step's own 0-to-1 position if a job is tracked.
    if current:
        # Pass the 0-to-1 value to the tracker.
        current.inner(value)
    # The caller can fall back to another way of reporting when this is False.
    return bool(current)


def read(count):
    """Count bytes read by the running step (see Tracker.read); does nothing when no job is tracked."""
    # Forward to the tracker.
    if current:
        # Pass the byte count to the tracker.
        current.read(count)


def report(value):
    """The job's own fraction of the whole, from a part that counts it itself. One line goes out: through the tracker when
    there is one, so that the two never compete, and directly when there is not."""
    # With a tracker, its monotonic rule and throttle apply.
    if current:
        # Pass the overall value to the tracker.
        current.overall(value)
    else:
        # No tracker: print the line directly (flush so the app sees it now).
        print(f'MEEDYA_PROGRESS={value:.3f}', flush=True)


def staged(folder, prefix):
    """The bytes in this job's own working folders of a kind beside an output: those carrying this process's marker.
    Another job's folder, and anything else there, is never counted or walked.

    Returns a function (for Tracker.step's watch argument) that does the measuring each time it is called."""
    # Imported inside the function rather than at the top of the file; reason not recorded (job_control does not import this module).
    import job_control

    # The measuring function handed back; it re-scans each call because staging folders come and go.
    def measure():
        try:
            # Running total of matching folders.
            total = 0
            # Look at each entry beside the output.
            for entry in os.scandir(folder):
                # Only folders with the right name prefix; follow_symlinks=False so a link is never entered.
                if entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False):
                    # Each staging folder holds a marker file naming the process that owns it.
                    marker = job_control.read_marker(entry.path)
                    # Count it only if it belongs to this very process, never to another job's folder.
                    if marker and marker.get('pid') == os.getpid():
                        # Add the folder's size to the total.
                        total += size_of(entry.path)
            # The bytes counted so far.
            return total
        # The folder cannot be read.
        except OSError:
            # The folder is missing or unreadable: nothing counted.
            return 0
    # Return the measuring function (a closure over the folder and prefix).
    return measure


@contextmanager
def writing(words, source, folder, prefix, share=2):
    """One job that mostly writes about the size of source into a staging folder and then checks it. share is how many
    times that size the whole job reads and writes.

    Use as `with writing(...) as tracker:`; the tracker is ended even if the body raises."""
    # The source's size sets the weight; at least 1 so the plan is never weightless.
    size = max(size_of(source), 1)
    # Plan: one write step, plus a read-only 'check' step of the remaining share when the job re-reads its output.
    tracker = begin([('write', words, 'write', size)] + ([('check', 'Checking the result', 'read', size * (share - 1))]
                                                         if share > 1 else []))
    try:
        # Start the write step, watching this process's own staging folders for growth.
        tracker.step('write', watch=staged(folder, prefix))
        # Hand control to the with-body; it may call tracker.step('check') later.
        yield tracker
    finally:
        # Always stop the watcher thread, even on an error or an early exit.
        end()
