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
from contextlib import contextmanager
import threading
import time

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

current = None


class Reporter:
    """The checks of one job: where to say things (report, phase, fraction) and the speed learned so far."""

    def __init__(self, report=None, phase=None, fraction=None, clock=time.monotonic, beat=True):
        self.report = report or (lambda text: None)
        self.phase = phase or (lambda text: None)
        self.fraction = fraction or (lambda value: None)
        self.clock = clock
        self.beat = beat
        self.lock = threading.RLock()
        self.active = None
        self.rate = None
        self.stop = threading.Event()
        self.thread = None
        self.beats = 0

    def start(self):
        """Start the helper thread that looks for silent steps and sends the alive line."""
        if self.thread is None:
            self.thread = threading.Thread(target=self._watch, daemon=True)
            self.thread.start()

    def close(self):
        """Stop the helper thread."""
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=5)
            self.thread = None

    def _watch(self):
        while not self.stop.wait(TICK):
            self.tick()

    def tick(self):
        """One look: creep a silent step, say the worker is alive, and remind the Run Log of a very long step."""
        with self.lock:
            self.beats += 1
            if self.beat and self.beats % 2 == 0:
                print('MEEDYA_BEAT=1', flush=True)
            step = self.active
            if not step:
                return
            now = self.clock()
            if QUIET <= now - step['moved'] <= CREEP_FOR * step['expected']:
                self._set(step, max(step['share'], self._creep(step, now)), real=False)
            if now - step['reminded'] >= STILL_EVERY:
                step['reminded'] = now
                self.report(f'Still {step["words"]}: {int(now - step["began"])} s so far.')

    def _creep(self, step, now):
        """The share of the step it has probably reached, from time alone. It is t / (t + expected) of CREEP_TOP: half way
        to the top when the step has run as long as expected, and still rising, ever more slowly, when it has run far
        longer (a slow drive), so that a step that overruns keeps moving rather than freezing."""
        # Time since the step last reported real work (or since it began, when it never has): the creep starts from the
        # share reached by real work and covers CREEP_TOP of what is left of the slice.
        silent = now - step['moved']
        return step['base'] + (1 - step['base']) * CREEP_TOP * silent / (silent + max(step['expected'], 0.001))

    def _set(self, step, share, real=True):
        share = min(max(share, step['share']), 1.0)
        step['share'] = share
        if real:
            step['moved'] = self.clock()
            step['base'] = share
        value = step['low'] + (step['high'] - step['low']) * share
        if value > step['sent'] + MIN_STEP:
            step['sent'] = value
            self.fraction(value)

    def enter(self, words, low, high, size=None, number=None):
        """Begin a step. number is (n, of) to name 'check n of m'."""
        with self.lock:
            now = self.clock()
            label = f'Check {number[0]} of {number[1]}: {words}' if number else words
            expected = (size / (self.rate or DEFAULT_RATE)) if size else DEFAULT_SECONDS
            step = {'words': words, 'low': low, 'high': max(high, low), 'share': 0.0, 'moved': now, 'began': now,
                    'reminded': now, 'sent': -1.0, 'base': 0.0, 'expected': max(expected, 1.0), 'size': size, 'label': label}
            step['outer'] = self.active
            self.active = step
            self.phase(label)
            self.report(f'Started: {label}')
            return step

    def leave(self, step, ok=True, quiet=False):
        """End a step: the bar goes to the end of its slice, the speed is learned and the Run Log says how long it took."""
        with self.lock:
            seconds = self.clock() - step['began']
            if ok and not quiet:
                self._set(step, 1.0, real=False)
                if step['size'] and seconds >= 2:
                    seen = step['size'] / seconds
                    self.rate = seen if self.rate is None else (self.rate + seen) / 2
            self.report(f'{"Finished" if ok else "Stopped"}: {step["label"]} ({seconds:.1f} s)')
            if self.active is step:
                self.active = step.get('outer')


def begin(report=None, phase=None, fraction=None, **options):
    """Start the checks of a job. fraction takes the caller's own 0..1 value; None where the bar is not moved here."""
    global current
    end()
    current = Reporter(report, phase, fraction, **options)
    current.start()
    return current


def end():
    """Finish the job's checks."""
    global current
    if current:
        current.close()
        current = None


def rescale(fraction):
    """Change where the bar value goes (a part of the job that has a bar of its own scale). Returns the one before."""
    if not current:
        return None
    before = current.fraction
    current.fraction = fraction or (lambda value: None)
    return before


@contextmanager
def scale(fraction):
    """Send the bar values of the checks inside the block to `fraction` (None: nowhere), then put the old sink back."""
    reporter = current
    before = rescale(fraction) if reporter else None
    try:
        yield
    finally:
        if reporter and current is reporter:
            reporter.fraction = before


@contextmanager
def check(words, low=0.0, high=1.0, size=None, number=None):
    """One named check that owns the slice low..high of the caller's scale. Does nothing without a job."""
    reporter = current
    if not reporter:
        yield None
        return
    step = reporter.enter(words, low, high, size, number)
    try:
        yield step
    except BaseException:
        reporter.leave(step, ok=False)
        raise
    reporter.leave(step)


def units(done, total):
    """The running check has done this much of this much (bytes, packets, tracks). Never moves the bar back."""
    reporter = current
    if not reporter or not total or total <= 0:
        return
    with reporter.lock:
        if reporter.active:
            reporter._set(reporter.active, min(done / total, 1.0))


def plan(low, high, items):
    """Split low..high among checks by weight. items is [(words, weight)]; returns [(words, low, high, (n, of))]."""
    total = sum(max(weight, 0) for _, weight in items) or 1
    at, found = low, []
    for number, (words, weight) in enumerate(items, 1):
        end_at = at + (high - low) * max(weight, 0) / total
        found.append((words, at, end_at, (number, len(items))))
        at = end_at
    return found


def start(words, low=0.0, high=1.0, size=None, number=None):
    """Begin a check where a with-block would mean re-indenting a long stretch of code. Pair it with finish()."""
    return current.enter(words, low, high, size, number) if current else None


def finish(step, ok=True, quiet=False):
    """End a check begun with start(). A step of None (no job running) is ignored. quiet leaves the bar where it is."""
    if step is not None and current:
        current.leave(step, ok, quiet)


class Sequence:
    """Checks that follow one another in a long stretch of code that cannot be indented into with-blocks.

    items is [(words, weight, bytes or None)]; the slice low..high is shared by weight and every step is named
    'Check n of m'. next() ends the step running and begins the next; done() ends the last one. Without a job
    running, both do nothing."""

    def __init__(self, low, high, items):
        self.steps = plan(low, high, [(words, weight) for words, weight, _ in items])
        self.sizes = [size for _, _, size in items]
        self.number = 0
        self.running = None

    def next(self):
        """End the step running, begin the next one (none is begun when the list is used up)."""
        finish(self.running)
        self.running = None
        if self.number < len(self.steps):
            words, low, high, label = self.steps[self.number]
            self.running = start(words, low, high, self.sizes[self.number], label)
            self.number += 1

    def done(self):
        """End the step running and leave the bar at the end of the whole slice."""
        finish(self.running)
        self.running = None
