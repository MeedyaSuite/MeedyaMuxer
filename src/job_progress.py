# Progress of a long job: one percentage that never goes back, the step in words, and movement inside long steps.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A job is a list of steps, each weighted by the bytes it is expected to read or write (D-146, #310).

The worker prints MEEDYA_PROGRESS=<fraction of the whole job> and MEEDYA_STEP=<json> with the step in words, its
kind ('read' or 'write'), how far it is (null where it cannot be told), the bytes left in it and the later steps,
so that the app can estimate the time left. Movement inside a step comes from what the step itself reports (inner),
from the packets read (read) and from the growth of the folder or file it writes (watch). The whole fraction only
ever goes forward and stays below 1: only the job itself says 1, when it has succeeded.
"""
from contextlib import contextmanager
import json
import os
import stat
import threading
import time

import check_steps

# Progress is printed at most this often, except when the step changes.
EVERY = 0.5
CEILING = 0.99
# A step's own measure never claims it is finished; the next step does.
STEP_CEILING = 0.98

current = None


def size_of(path):
    """The bytes a file, or everything in a folder, holds now. A missing place holds none."""
    try:
        info = os.lstat(path)
        # A link is counted as the link, never followed.
        if stat.S_ISDIR(info.st_mode):
            return sum(size_of(entry.path) for entry in os.scandir(path))
        return info.st_size
    except OSError:
        return 0


class Tracker:
    def __init__(self, plan=(), say=None, clock=time.monotonic):
        """plan is [(key, words, kind, bytes)] in the order expected."""
        self.plan = [(key, words, kind, max(int(size), 1)) for key, words, kind, size in plan]
        self.say = say or (lambda line: print(line, flush=True))
        self.clock = clock
        self.lock = threading.RLock()
        self.total = sum(item[3] for item in self.plan) or 1
        self.done = 0
        self.fraction = 0.0
        self.step_now = None
        self.read_bytes = 0
        self.written = 0
        self.inner_value = None
        self.watched = None
        self.printed = 0.0
        self.stop = threading.Event()
        self.thread = None
        # The check_steps step running for the current step, if the checks report here.
        self.check = None

    def step(self, key, words=None, kind=None, size=None, watch=None):
        """Begin a step. A planned step is named by its key; another is added, with the words and size given."""
        # The check of the step before ends, and the next begins, outside this tracker's lock: the check's helper thread
        # takes its own lock and then this one, so taking them the other way round could deadlock.
        finished, self.check = self.check, None
        check_steps.finish(finished)
        with self.lock:
            self._finish_step()
            found = next((item for item in self.plan if item[0] == key), None)
            if found:
                self.plan.remove(found)
                _, planned_words, planned_kind, planned_size = found
                words, kind = words or planned_words, kind or planned_kind
                expected = max(int(size or planned_size), 1)
                self.total += expected - planned_size
            else:
                # A step that was not planned, such as the join made again.
                expected = max(int(size or 1), 1)
                self.total += expected
            self.step_now = (words or str(key), kind or 'write', expected)
            self.read_bytes, self.written, self.inner_value = 0, 0, None
            # watch is a path, or a function that says how many bytes the step's files hold now.
            measure = watch if callable(watch) else (lambda: size_of(watch)) if watch else None
            self.watched = (measure, measure()) if measure else None
            self._emit(True)
            words_now, size_now = self.step_now[0], self.step_now[2]
        self._start_watching()
        # A join's steps are named checks too when the checks report to this tracker (#405): the Run Log gets a line at
        # the start and end of each with its time, and a step that reads or writes silently still moves its bar.
        reporter = check_steps.current
        if reporter is not None and reporter.fraction is inner:
            self.check = check_steps.start(words_now, 0.0, 1.0, size_now)

    def overall(self, value):
        """A part reports the whole job's fraction (its own scale): it only ever raises the whole."""
        with self.lock:
            self.fraction = max(self.fraction, min(float(value), CEILING))
            self._emit(True)

    def inner(self, value):
        """How far the step is by its own account, from 0 to 1."""
        with self.lock:
            self.inner_value = max(self.inner_value or 0.0, min(float(value), 1.0))
            self._emit()

    def read(self, count):
        with self.lock:
            if self.step_now:
                self.read_bytes += count
                self._emit()

    def sample(self):
        """Measure what the watched place has gained."""
        with self.lock:
            if self.watched:
                measure, start = self.watched
                self.written = max(self.written, measure() - start)
                self._emit()

    def _measure(self):
        if not self.step_now:
            return None
        if self.inner_value is not None:
            return min(self.inner_value, STEP_CEILING)
        moved = self.read_bytes + self.written
        return min(moved / self.step_now[2], STEP_CEILING) if moved else None

    def _finish_step(self):
        if self.step_now:
            self.done += self.step_now[2]
            self.step_now = None
        self.watched = None

    def _emit(self, always=False):
        measured = self._measure()
        within = (measured or 0.0) * (self.step_now[2] if self.step_now else 0)
        self.fraction = max(self.fraction, min((self.done + within) / max(self.total, 1), CEILING))
        now = self.clock()
        if not always and now - self.printed < EVERY:
            return
        self.printed = now
        if self.step_now:
            words, kind, expected = self.step_now
            self.say('MEEDYA_STEP=' + json.dumps({
                'step': words, 'kind': kind, 'inner': None if measured is None else round(measured, 4),
                'bytes': expected, 'left': int(expected * (1 - (measured or 0.0))),
                'later': [{'kind': item[2], 'bytes': item[3]} for item in self.plan]}))
        self.say(f'MEEDYA_PROGRESS={self.fraction:.3f}')

    def _start_watching(self):
        """One light thread: it measures what is being written and, every two seconds, says the worker is alive, so
        that a long silent step (a check, hashing, re-compression) still shows the job has not hung."""
        if self.thread:
            return

        def watching():
            beats = 0
            while not self.stop.wait(1.0):
                self.sample()
                beats += 1
                if beats % 2 == 0:
                    self.say('MEEDYA_BEAT=1')

        self.thread = threading.Thread(target=watching, daemon=True)
        self.thread.start()

    def close(self):
        # The last step's check ends with the job.
        finished, self.check = self.check, None
        check_steps.finish(finished, quiet=True)
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=5)


# The tracker of the running job. Every call below does nothing when there is none.
def begin(plan=()):
    global current
    end()
    current = Tracker(plan)
    return current


def end():
    global current
    if current:
        current.close()
        current = None


def checks_done():
    """The step running is over and its check is logged with its time, before the job says 100 percent."""
    if current:
        finished, current.check = current.check, None
        check_steps.finish(finished)


def step(*args, **named):
    if current:
        current.step(*args, **named)


def inner(value):
    """True when a tracker took it."""
    if current:
        current.inner(value)
    return bool(current)


def read(count):
    if current:
        current.read(count)


def report(value):
    """The job's own fraction of the whole, from a part that counts it itself. One line goes out: through the tracker when
    there is one, so that the two never compete, and directly when there is not."""
    if current:
        current.overall(value)
    else:
        print(f'MEEDYA_PROGRESS={value:.3f}', flush=True)


def staged(folder, prefix):
    """The bytes in this job's own working folders of a kind beside an output: those carrying this process's marker.
    Another job's folder, and anything else there, is never counted or walked."""
    import job_control

    def measure():
        try:
            total = 0
            for entry in os.scandir(folder):
                if entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False):
                    marker = job_control.read_marker(entry.path)
                    if marker and marker.get('pid') == os.getpid():
                        total += size_of(entry.path)
            return total
        except OSError:
            return 0
    return measure


@contextmanager
def writing(words, source, folder, prefix, share=2):
    """One job that mostly writes about the size of source into a staging folder and then checks it. share is how many
    times that size the whole job reads and writes."""
    size = max(size_of(source), 1)
    tracker = begin([('write', words, 'write', size)] + ([('check', 'Checking the result', 'read', size * (share - 1))]
                                                         if share > 1 else []))
    try:
        tracker.step('write', watch=staged(folder, prefix))
        yield tracker
    finally:
        end()
