# Progress for the long checking steps of a job (verifying tracks, comparing packets, writing a package): #405.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A long check that says nothing looks hung, so every check of a remux, a join or a package is a named step.

A step is entered with `with check_steps.check('Comparing the packets of the original', low, high, size=bytes):`.
`low` and `high` are the part of the caller's own 0..1 scale the step owns, so the bar moves through the whole job
instead of parking near the end. While the step runs:

* the code doing the work may call `check_steps.units(done, total)` (bytes or packets read of the total), which
  moves the bar to the same share of the step's slice: that is real progress;
* if a step says nothing for `QUIET` seconds (a program that gives no count, such as one FFmpeg run), the bar creeps
  inside the slice by an estimate from the time the step has run and the time it should take at the speed this job has
  measured for earlier checks (or a default). It never passes `CREEP_TOP` of the slice, so it never claims the step is
  done: only leaving the step does that. The creep stops after `CREEP_FOR` times the expected time, so a step that has
  hung stops moving the bar and the app's 'No progress seen' notice appears. It is an estimate, and the only part that is
  not a count of work done;
* the Run Log gets one line when the step starts and one when it ends with how long it took, and the stage name the
  app shows (the statistics phase) names the check, for example 'Check 3 of 6: comparing ...';
* a line `MEEDYA_BEAT=1` is sent every two seconds so the app knows the worker is alive.

Nothing here changes what is checked. With no job configured (`begin` not called) every function does nothing, so
the same code runs unchanged from tests and from the other tools.
"""
# contextmanager turns a generator function into a with-statement helper (see check() and scale()).
# https://docs.python.org/3/library/contextlib.html
from contextlib import contextmanager
# threading: the watcher runs on its own thread so a silent step can still move the bar. https://docs.python.org/3/library/threading.html
import threading
# time.monotonic is the default clock: it never goes backwards if the system clock is changed. https://docs.python.org/3/library/time.html
import time

# Tuning constants. Each one is a plain number so tests can read them; the Reporter takes a `clock` argument to fake time.
# Seconds of silence from a step before the bar creeps by an estimate.
QUIET = 3.0
# How often the helper thread looks, in seconds.
TICK = 1.0
# The creep covers at most this share of what is left of the step's slice after its last real progress: leaving the step
# finishes it.
CREEP_TOP = 0.9
# The creep stops when a step has run this many times as long as expected, so a step that has truly hung stops moving the
# bar and the app's 'No progress seen' notice appears (D-146: say plainly when nothing advances).
CREEP_FOR = 4.0
# Bytes a second assumed for a check until this job has measured one.
DEFAULT_RATE = 150e6
# A step without a known size is assumed to last this long, in seconds, for the creep.
DEFAULT_SECONDS = 60.0
# The bar is told only when it moves by more than this: the lines carry three decimals, and the app ignores less.
MIN_STEP = 0.001
# A still-running step says so in the Run Log this often, in seconds.
STILL_EVERY = 60.0

# The one Reporter for the running job, or None when no job is configured. begin() sets it, end() clears it. Module-level
# global state: only one job's checks run in a worker process at a time.
current = None


# One job's checking progress. A step is a dict (words, low, high, share, moved, began, reminded, sent, base, expected,
# size, label, outer) kept in `active`; steps nest through 'outer'. Methods take `lock` because the watcher thread and the
# worker thread both touch the active step. Output goes only through the three callbacks and the MEEDYA_BEAT line on stdout.
class Reporter:
    """The checks of one job: where to say things (report, phase, fraction) and the speed learned so far."""

    # report(text) writes a Run Log line; phase(text) names the stage shown in the app; fraction(value) moves the bar. Each
    # defaults to a function that ignores its input so callers may leave any of them out.
    def __init__(self, report=None, phase=None, fraction=None, clock=time.monotonic, beat=True):
        # `or` picks the default no-op when the caller passed None.
        self.report = report or (lambda text: None)
        # Same pattern for the stage callback.
        self.phase = phase or (lambda text: None)
        # And for the bar callback.
        self.fraction = fraction or (lambda value: None)
        # Time source (replaceable in tests).
        self.clock = clock
        # Whether to print the alive line; tests turn it off.
        self.beat = beat
        # RLock (re-entrant) because enter/leave/_set call each other while holding it.
        self.lock = threading.RLock()
        # The step now running, or None.
        self.active = None
        # Bytes per second measured from finished steps; None until the first one.
        self.rate = None
        # Event the watcher waits on; set by close() to end the thread promptly.
        self.stop = threading.Event()
        # The watcher thread, started by start().
        self.thread = None
        # Number of watcher ticks so far; every second tick sends the alive line.
        self.beats = 0

    # Start the watcher thread once (a second call does nothing). daemon=True means the thread never keeps the worker alive.
    def start(self):
        """Start the helper thread that looks for silent steps and sends the alive line."""
        # Only start the thread once.
        if self.thread is None:
            # daemon=True: the thread ends with the worker.
            self.thread = threading.Thread(target=self._watch, daemon=True)
            # Begin running _watch.
            self.thread.start()

    # Stop the watcher: set the event, wait up to 5 seconds for the thread to end, then forget it.
    def close(self):
        """Stop the helper thread."""
        # Wakes the thread at once, instead of waiting out the TICK delay.
        self.stop.set()
        # A thread exists.
        if self.thread:
            # Wait up to five seconds for it to finish.
            self.thread.join(timeout=5)
            # Forget it.
            self.thread = None

    # Watcher thread body. Event.wait(TICK) sleeps TICK seconds and returns True early only when stop is set, so the loop
    # ends cleanly on close().
    def _watch(self):
        # Loop until the stop event is set; wait() doubles as the one-second sleep.
        while not self.stop.wait(TICK):
            # One look at the job's state.
            self.tick()

    # Public so tests can drive it without the thread.
    def tick(self):
        """One look: creep a silent step, say the worker is alive, and remind the Run Log of a very long step."""
        # Hold the lock so the active step cannot change while it is read.
        with self.lock:
            # Count this look.
            self.beats += 1
            # With TICK of 1 s, every second look is every two seconds, as the app expects (see module notes).
            if self.beat and self.beats % 2 == 0:
                # flush=True makes the line reach the app at once instead of waiting in the output buffer.
                print('MEEDYA_BEAT=1', flush=True)
            # The step that is running, if any.
            step = self.active
            # No step running: only the alive line was due.
            if not step:
                # Nothing more to do on this tick.
                return
            # Current time from the (possibly fake) clock.
            now = self.clock()
            # Creep only when the step has been silent for QUIET seconds and has not overrun CREEP_FOR times its expected time.
            if QUIET <= now - step['moved'] <= CREEP_FOR * step['expected']:
                # The bar never moves back: take the larger of the share already shown and the estimate. real=False keeps it an estimate,
                # so it does not count as the step having reported work.
                self._set(step, max(step['share'], self._creep(step, now)), real=False)
            # Remind the Run Log once a minute that the step is still running.
            if now - step['reminded'] >= STILL_EVERY:
                # Remember when the last reminder was sent.
                step['reminded'] = now
                # int(...) drops fractions of a second for a tidy line.
                self.report(f'Still {step["words"]}: {int(now - step["began"])} s so far.')

    # Estimated share of the step reached, from time alone. See the docstring for the formula.
    def _creep(self, step, now):
        """The share of the step it has probably reached, from time alone. It is t / (t + expected) of CREEP_TOP: half way
        to the top when the step has run as long as expected, and still rising, ever more slowly, when it has run far
        longer (a slow drive), so that a step that overruns keeps moving rather than freezing."""
        # Time since the step last reported real work (or since it began, when it never has): the creep starts from the
        # share reached by real work and covers CREEP_TOP of what is left of the slice.
        # silent: seconds since the last real progress. The result is base + (1 - base) * CREEP_TOP * silent / (silent + expected),
        # with expected floored at 0.001 so the division is never by zero.
        silent = now - step['moved']
        # base + (1 - base) * CREEP_TOP * silent / (silent + expected).
        return step['base'] + (1 - step['base']) * CREEP_TOP * silent / (silent + max(step['expected'], 0.001))

    # Move a step's share of its slice forward (never backward, never past 1.0) and tell the bar if it moved enough.
    # real=True means the code reported actual work: it resets the 'last moved' time and the base the creep starts from.
    def _set(self, step, share, real=True):
        # Clamp: not below the share already reached, not above 1.
        share = min(max(share, step['share']), 1.0)
        # Store the new share.
        step['share'] = share
        # Real progress, not an estimate.
        if real:
            # The step has just shown life: restart the quiet timer.
            step['moved'] = self.clock()
            # Future creeping starts from here.
            step['base'] = share
        # Map the step's 0..1 share into its slice low..high of the caller's scale.
        value = step['low'] + (step['high'] - step['low']) * share
        # Send only changes bigger than MIN_STEP, so tiny moves do not flood the output.
        if value > step['sent'] + MIN_STEP:
            # Remember the last value sent.
            step['sent'] = value
            # Tell the bar (a no-op if the caller gave no fraction callback).
            self.fraction(value)

    # Begin a step. `size` is bytes to be read (used to estimate the time); `number` is (n, of) to name 'Check n of m'.
    # Side effects: replaces `active` (the old one is kept as 'outer'), names the stage and writes a 'Started:' line. Returns the step.
    def enter(self, words, low, high, size=None, number=None):
        """Begin a step. number is (n, of) to name 'check n of m'."""
        # Hold the lock so the watcher cannot change the step while it is built.
        with self.lock:
            # Start time of the step.
            now = self.clock()
            # The name shown to the person.
            label = f'Check {number[0]} of {number[1]}: {words}' if number else words
            # Expected seconds: size over the measured rate (or the default rate), else the default duration.
            expected = (size / (self.rate or DEFAULT_RATE)) if size else DEFAULT_SECONDS
            # 'sent' starts at -1 so the first value is always sent; 'high' is never below 'low'; expected is at least 1 s.
            step = {'words': words, 'low': low, 'high': max(high, low), 'share': 0.0, 'moved': now, 'began': now,
                    'reminded': now, 'sent': -1.0, 'base': 0.0, 'expected': max(expected, 1.0), 'size': size, 'label': label}
            # Link to the step that was running, so nested steps restore it on leaving.
            step['outer'] = self.active
            # This is now the running step.
            self.active = step
            # Tell the app which check is running.
            self.phase(label)
            # And the Run Log.
            self.report(f'Started: {label}')
            # Return the new step.
            return step

    # End a step. ok=False means it ended by an error or stop; quiet=True leaves the bar where it is and learns no speed.
    # Side effects: may move the bar to the end of the slice, update the learned rate, write the Run Log line, restore `active`.
    def leave(self, step, ok=True, quiet=False):
        """End a step: the bar goes to the end of its slice, the speed is learned and the Run Log says how long it took."""
        # Hold the lock while the step ends.
        with self.lock:
            # How long the step took.
            seconds = self.clock() - step['began']
            # Only a successful, non-quiet step finishes its slice.
            if ok and not quiet:
                # real=False: leaving is not 'work reported'; the slice just ends.
                self._set(step, 1.0, real=False)
                # Learn a speed only from steps with a known size that ran at least two seconds (shorter timings are too noisy).
                if step['size'] and seconds >= 2:
                    # Observed bytes per second.
                    seen = step['size'] / seconds
                    # The first sample is taken as is; later ones are averaged with the old (a simple moving blend).
                    self.rate = seen if self.rate is None else (self.rate + seen) / 2
            # Nested f-string quotes: the inner double quotes pick the word, the outer single quotes enclose the whole string.
            # How much a long check read and how fast, so that a slow drive can be told from a slow step (#519).
            if ok and not quiet and step['size'] and seconds >= 2:
                self.report(f'{step["label"]}: {step["size"] / 1e9:.1f} GB at about '
                            f'{step["size"] / seconds / 1e6:.0f} MB/s.')
            self.report(f'{"Finished" if ok else "Stopped"}: {step["label"]} ({seconds:.1f} s)')
            # Restore the outer step only if this step is still the current one.
            if self.active is step:
                # The outer step becomes the running step again.
                self.active = step.get('outer')


# Start the checks of a job, replacing any earlier set. The three callbacks are described on Reporter. Extra keyword
# options (clock, beat) pass through. Returns the new Reporter. Side effect: starts the watcher thread.
def begin(report=None, phase=None, fraction=None, **options):
    """Start the checks of a job. fraction takes the caller's own 0..1 value; None where the bar is not moved here."""
    # `global` lets this function rebind the module-level `current`.
    global current
    # End any earlier job first so its thread is stopped.
    end()
    # The new job's Reporter.
    current = Reporter(report, phase, fraction, **options)
    # Start its watcher thread.
    current.start()
    # Return the Reporter.
    return current


# Stop the watcher and forget the job; afterwards every helper in this module does nothing.
def end():
    """Finish the job's checks."""
    # Rebind the module-level `current`.
    global current
    # Only if a job exists.
    if current:
        # Stop its thread.
        current.close()
        # Forget it.
        current = None


# Swap the bar callback while a job is running. Returns the previous callback (for scale() to restore), or None with no job.
def rescale(fraction):
    """Change where the bar value goes (a part of the job that has a bar of its own scale). Returns the one before."""
    # No job.
    if not current:
        # With no job there is no previous callback.
        return None
    # The old callback, to hand back.
    before = current.fraction
    # None means 'move no bar'.
    current.fraction = fraction or (lambda value: None)
    # The old callback.
    return before


# Context manager: inside the block bar values go to `fraction` (a part of the job with its own 0..1 scale).
@contextmanager
def scale(fraction):
    """Send the bar values of the checks inside the block to `fraction` (None: nowhere), then put the old sink back."""
    # Capture the reporter so the restore only applies to the same job.
    reporter = current
    # `before` is the old callback, or None when no job is running.
    before = rescale(fraction) if reporter else None
    # try/finally restores the sink even when the block raises.
    try:
        # Run the caller's block here.
        yield
    finally:
        # If the job ended or was replaced inside the block, do not touch the new one.
        if reporter and current is reporter:
            # Put the old callback back.
            reporter.fraction = before


# The main way to name a check: `with check(...) as step:`. Yields the step (or None when no job). If the block raises,
# the step is closed as Stopped and the error continues up (BaseException also covers stops by KeyboardInterrupt/SystemExit).
@contextmanager
def check(words, low=0.0, high=1.0, size=None, number=None):
    """One named check that owns the slice low..high of the caller's scale. Does nothing without a job."""
    # Capture the current job once.
    reporter = current
    # No job: run the block with nothing recorded, and return.
    if not reporter:
        # Run the caller's block with no step recorded.
        yield None
        # Nothing more to do.
        return
    # Begin the step.
    step = reporter.enter(words, low, high, size, number)
    # Errors need the Stopped line, so wrap the block.
    try:
        # The caller's work happens here.
        yield step
    # Catches anything that unwinds the block.
    except BaseException:
        # Close the step as not ok.
        reporter.leave(step, ok=False)
        # Re-raise the same error unchanged.
        raise
    # Normal end of the block: close the step as ok.
    reporter.leave(step)


# Report real progress of the running check: `done` of `total` (bytes, packets or tracks). Ignored without a job or step,
# or when total is zero or negative. The bar never moves back (see _set).
def units(done, total):
    """The running check has done this much of this much (bytes, packets, tracks). Never moves the bar back."""
    # Capture the job.
    reporter = current
    # Nothing to do without a job or with a useless total (also avoids dividing by zero).
    if not reporter or not total or total <= 0:
        # Nothing to report: no job or no usable total.
        return
    # Hold the lock because the watcher thread may be creeping the same step.
    with reporter.lock:
        # Only when a step is running.
        if reporter.active:
            # min(..., 1.0) stops a done above total (a rounding overshoot) going past the end of the slice.
            reporter._set(reporter.active, min(done / total, 1.0))


# Divide the slice low..high among several checks by weight. Returns (words, low, high, (n, of)) for each. A weight of
# 0 or less counts as 0. If every weight is 0 the divisor falls back to 1, so every slice then has no width.
def plan(low, high, items):
    """Split low..high among checks by weight. items is [(words, weight)]; returns [(words, low, high, (n, of))]."""
    # Sum of weights; `or 1` avoids dividing by zero when all weights are zero.
    total = sum(max(weight, 0) for _, weight in items) or 1
    # `at` is where the next slice starts; `found` collects the result.
    at, found = low, []
    # enumerate(items, 1) numbers the checks from 1 for 'Check n of m'.
    for number, (words, weight) in enumerate(items, 1):
        # This slice ends after its weighted share of the whole width.
        end_at = at + (high - low) * max(weight, 0) / total
        # Record it with its position out of the total number.
        found.append((words, at, end_at, (number, len(items))))
        # The next slice starts where this one ended.
        at = end_at
    # The list of steps.
    return found


# Non-with form of check(): begin a step and return it (None without a job). Used where re-indenting a long stretch of
# code into a with-block would be risky. The caller must pair it with finish().
def start(words, low=0.0, high=1.0, size=None, number=None):
    """Begin a check where a with-block would mean re-indenting a long stretch of code. Pair it with finish()."""
    # Conditional expression: None when there is no job.
    return current.enter(words, low, high, size, number) if current else None


# Non-with end of a step begun with start(). Safe with None or no job.
def finish(step, ok=True, quiet=False):
    """End a check begun with start(). A step of None (no job running) is ignored. quiet leaves the bar where it is."""
    # Both must hold: a step to end and a job to end it in.
    if step is not None and current:
        # End the step.
        current.leave(step, ok, quiet)


# A fixed list of checks that run one after another in code that cannot use with-blocks. The slice is split by weight
# when the object is made; next() moves on, done() finishes. Nothing is reported without a job.
class Sequence:
    """Checks that follow one another in a long stretch of code that cannot be indented into with-blocks.

    items is [(words, weight, bytes or None)]; the slice low..high is shared by weight and every step is named
    'Check n of m'. next() ends the step running and begins the next; done() ends the last one. Without a job
    running, both do nothing."""

    # Split the slice by weight; the third item of each tuple (bytes) is kept apart in `sizes`.
    def __init__(self, low, high, items):
        # Slices of the range, by weight.
        self.steps = plan(low, high, [(words, weight) for words, weight, _ in items])
        # Sizes in the same order as the steps (None where the size is unknown).
        self.sizes = [size for _, _, size in items]
        # How many steps have been begun.
        self.number = 0
        # The step now running, or None.
        self.running = None

    # Finish the running step and begin the next one, if any are left.
    def next(self):
        """End the step running, begin the next one (none is begun when the list is used up)."""
        # Ending None is harmless (finish ignores it).
        finish(self.running)
        # Nothing is running until the next is begun.
        self.running = None
        # Steps remain.
        if self.number < len(self.steps):
            # The planned slice and its label tuple ((n, of)) for the next step.
            words, low, high, label = self.steps[self.number]
            # Begin it, passing the size for the time estimate.
            self.running = start(words, low, high, self.sizes[self.number], label)
            # Count it as begun.
            self.number += 1

    # Finish the last step; the bar then sits at the end of that step's slice.
    def done(self):
        """End the step running and leave the bar at the end of the whole slice."""
        # End the running step.
        finish(self.running)
        # Forget it.
        self.running = None
