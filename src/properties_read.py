# Read one file for the Properties tab: tools in parallel with time limits, partial results, a cache (D-192).
# Copyright © 2026 MWBM Partners. All rights reserved.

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
import hashlib
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

import properties_model

TOOL_LIMIT = 30
OUR_LIMIT = 30
OVERALL_LIMIT = 60
OUTPUT_CAP = 64 * 1024 * 1024
ERROR_CAP = 64 * 1024
CACHE_ENTRIES = 200
CACHE_BYTES = 100 * 1024 * 1024
STOPPED = 130


class ToolResult:
    def __init__(self, state, out=b'', err='', seconds=0.0, message=''):
        self.state, self.out, self.err, self.seconds, self.message = state, out, err, seconds, message


children = []
children_lock = threading.RLock()   # re-entrant, so a stop request that arrives while this thread holds it cannot deadlock
LOCALE = 'en_US.UTF-8'


def tool_env(base=None):
    """The environment for a program we run: the locale is stated, never inherited, so a tool prints the same text (and
    the same decimal point and encoding) whatever the person's own settings are."""
    env = dict(os.environ if base is None else base)
    env['LC_ALL'] = LOCALE
    env['LANG'] = LOCALE
    return env


_real_popen = subprocess.Popen
_tracking = {'count': 0, 'stopping': False, 'worker': False}


class TrackedPopen(_real_popen):
    """Every program started while a read is running (ours, or one a check starts itself) is put in its own process group
    and written in `children`, so stopping the read stops it too."""

    def __init__(self, args, *more, **options):
        if _tracking['stopping']:   # the read is over or was stopped: a check that wakes up late starts nothing
            raise OSError('The read has stopped, so no new program is started.')
        options.setdefault('start_new_session', True)
        if options.get('env') is None:
            options['env'] = tool_env()
        super().__init__(args, *more, **options)
        with children_lock:
            children[:] = [c for c in children if c.poll() is None]
            children.append(self)


def worker_mode():
    """The `--properties` command is a program that ends by itself with os._exit: from here on every program is tracked
    until it ends, and none is started once stopping has begun."""
    _tracking['worker'] = True
    track_programs(True)


def track_programs(on):
    with children_lock:
        if on and _tracking['count'] == 0:
            _tracking['stopping'] = False
        if not on and _tracking['worker']:
            return
        _tracking['count'] += 1 if on else -1
        subprocess.Popen = TrackedPopen if _tracking['count'] > 0 else _real_popen


def stop_group(process):
    """End a program and everything it started: its own process group."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            break
        try:
            process.wait(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            continue


def stop_all():
    _tracking['stopping'] = True
    got = children_lock.acquire(timeout=1)   # never wait for ever: this runs inside a signal handler
    try:
        running = list(children)
    finally:
        if got:
            children_lock.release()
    for process in running:
        if process.poll() is None:
            stop_group(process)


def run_tool(argv, limit=TOOL_LIMIT, cap=OUTPUT_CAP, env=None, name='The program'):
    """Run a program with a time limit and an output cap. Never raises for a program's own failure: the result says
    done, failed, timedOut or missing, and (for failed) what the program said."""
    started = time.monotonic()
    if _tracking['stopping'] and _tracking['count'] > 0:
        return ToolResult('failed', message=f'{name} was not started: the read has stopped.')
    try:
        process = _real_popen([str(a) for a in argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True, env=tool_env(env) if env is not None else tool_env())
    except FileNotFoundError:
        return ToolResult('missing', message=f'{name} was not found.')
    except OSError as error:
        return ToolResult('failed', message=f'{name} could not start: {error.strerror or error}')
    with children_lock:
        children.append(process)
    chunks, errors, over = [], [], []

    def drain(stream, into, size, mark):
        total = 0
        try:
            while True:
                block = stream.read(65536)
                if not block:
                    return
                total += len(block)
                if total > size:
                    if mark:
                        over.append(True)
                        stop_group(process)
                    return
                into.append(block)
        except (OSError, ValueError):
            return

    readers = [threading.Thread(target=drain, args=(process.stdout, chunks, cap, True), daemon=True),
               threading.Thread(target=drain, args=(process.stderr, errors, ERROR_CAP, False), daemon=True)]
    for reader in readers:
        reader.start()
    timed_out = False
    try:
        process.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        timed_out = True
        stop_group(process)
    finally:
        for reader in readers:
            reader.join(timeout=2)
        with children_lock:
            if process in children:
                children.remove(process)
        for stream in (process.stdout, process.stderr):
            try:
                stream.close()
            except OSError:
                pass
    seconds = time.monotonic() - started
    if timed_out:
        return ToolResult('timedOut', seconds=seconds, message=f'{name} did not finish within {limit} s.')
    if over:
        return ToolResult('failed', seconds=seconds, message=f'{name} printed more than {cap // (1024 * 1024)} MB, so it was stopped.')
    text = b''.join(errors).decode('utf-8', 'replace').strip()
    if process.returncode:
        last = (text.splitlines() or [f'It stopped with status {process.returncode}.'])[-1][:300]
        return ToolResult('failed', b''.join(chunks), text, seconds, f'{name}: {last}')
    return ToolResult('done', b''.join(chunks), text, seconds)


def parse_json(result, name):
    """The parsed JSON of a finished tool, or (None, a result that says why not)."""
    if result.state != 'done':
        return None, result
    try:
        value = json.loads(result.out.decode('utf-8', 'replace'))
    except (ValueError, RecursionError):
        return None, ToolResult('failed', seconds=result.seconds, message=f'{name} gave output that could not be read.')
    if not isinstance(value, dict):
        return None, ToolResult('failed', seconds=result.seconds, message=f'{name} gave output in an unexpected form.')
    return value, result


# ----------------------------------------------------------------------------------------------------------------
# The cache
# ----------------------------------------------------------------------------------------------------------------
def identity(path, status, versions, build):
    parts = [os.path.realpath(path), str(status.st_size), str(status.st_mtime_ns), str(status.st_ino), str(status.st_dev),
             str(properties_model.SCHEMA), str(build)] + [f'{k}={versions[k]}' for k in sorted(versions)]
    return hashlib.sha256('\n'.join(parts).encode('utf-8', 'replace')).hexdigest()


def cached(folder, key):
    path = Path(folder) / f'{key}.json'
    try:
        with open(path, 'rb') as handle:
            if os.fstat(handle.fileno()).st_size > 64 * 1024 * 1024:
                return None
            data = json.loads(handle.read().decode('utf-8'))
        os.utime(path, None)
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and data.get('schema') == properties_model.SCHEMA else None


def prune(folder, entries=CACHE_ENTRIES, size=CACHE_BYTES, keep=()):
    """Remove the least recently used cache files until the folder is within its bounds. Only our own `<64 hex>.json` files
    and old run files are touched, one at a time (never a folder)."""
    try:
        listing = [(entry.stat().st_mtime, entry.stat().st_size, entry.path) for entry in os.scandir(folder)
                   if entry.is_file(follow_symlinks=False) and entry.name.endswith('.json')]
    except OSError:
        return 0
    now = time.time()
    removed = 0
    for modified, _, path in list(listing):
        name = os.path.basename(path)
        if name.startswith('run-') and now - modified > 86400 and path not in keep:
            try:
                os.unlink(path)
                removed += 1
            except OSError:
                pass
            listing.remove((modified, _, path))
    entries_only = sorted((item for item in listing if len(os.path.basename(item[2])) == 69 and item[2] not in keep))
    total = sum(item[1] for item in entries_only)
    while entries_only and (len(entries_only) > entries or total > size):
        modified, length, path = entries_only.pop(0)
        try:
            os.unlink(path)
            removed += 1
        except OSError:
            pass
        total -= length
    return removed


def write_json(folder, name, data):
    """Write atomically and return the path. The folder is made if needed (one level; never recursive removal)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / name
    handle, temporary = tempfile.mkstemp(prefix='.writing-', suffix='.tmp', dir=folder)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            json.dump(data, out, ensure_ascii=False, allow_nan=False)
        os.replace(temporary, final)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return final


# ----------------------------------------------------------------------------------------------------------------
# One read
# ----------------------------------------------------------------------------------------------------------------
def regular_file(path):
    """The file's status, or a plain reason it cannot be read: only regular files, never folders, devices or pipes."""
    text = str(path)
    if not os.path.isabs(text) or text.startswith('-'):
        raise ValueError('Give the full path of a file.')
    try:
        status = os.stat(text)
    except OSError as error:
        raise ValueError(f'The file cannot be read: {error.strerror or error}') from None
    if not stat.S_ISREG(status.st_mode):
        raise ValueError('Choose a regular media file, not a folder or a device.')
    return status


def merge_ours(parts):
    """What our checks found, joined: {'file': {...}, 'streams': {index: {...}}, 'chapters': [...]}."""
    result = {'file': {}, 'streams': {}, 'chapters': []}
    for part in parts:
        if not isinstance(part, dict):
            continue
        result['file'].update(part.get('file') or {})
        for index, facts in (part.get('streams') or {}).items():
            result['streams'].setdefault(str(index), {}).update(facts)
        result['chapters'].extend(part.get('chapters') or [])
    return result


def read_properties(path, plan, publish, say=lambda text: None, limits=None):
    """Read one file and publish revisions. `plan` is what the caller found (see remux_helper.properties_plan):
    ffprobe, mediainfo, mediainfo_text, mediainfo_full (argv lists or None when the program is not installed), versions,
    after_ffprobe (function of the parsed JSON), make_checks (function of the parsed FFprobe JSON giving
    [(name, function, limit)]), cache (folder or None), build. Returns the last model."""
    limits = limits or {}
    tool_limit = limits.get('tool', TOOL_LIMIT)
    overall = limits.get('overall', OVERALL_LIMIT)
    cap = limits.get('cap', OUTPUT_CAP)
    started = time.monotonic()
    status = regular_file(path)
    track_programs(True)
    try:
        return _read(path, plan, publish, say, limits, started, status, tool_limit, overall, cap)
    finally:
        track_programs(False)


def _read(path, plan, publish, say, limits, started, status, tool_limit, overall, cap):
    versions = dict(plan.get('versions') or {})
    key = identity(path, status, versions, plan.get('build', ''))
    folder = plan.get('cache')
    file_facts = {'name': os.path.basename(str(path)), 'path': str(path), 'size': status.st_size,
                  'modified': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(status.st_mtime)),
                  'device': status.st_dev, 'inode': status.st_ino}
    now = time.strftime('%Y-%m-%dT%H:%M:%S')
    revision_files = []

    def emit(model):
        model['file'] = {**file_facts, **(model.get('file') or {})}
        model['readAt'] = now
        target = Path(folder) if folder else Path(tempfile.gettempdir()) / 'MeedyaProperties'
        written = write_json(target, f'run-{os.getpid()}-{model["revision"]}.json', model)
        revision_files.append(written)
        publish(str(written))

    if folder:
        hit = cached(folder, key)
        if hit:
            hit['revision'] = 2
            hit['cached'] = True
            emit(hit)
            return hit
    jobs = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, argv in (('ffprobe', plan.get('ffprobe')), ('mediainfo', plan.get('mediainfo')),
                           ('mediainfoText', plan.get('mediainfo_text')), ('mediainfoFullText', plan.get('mediainfo_full'))):
            if argv:
                jobs[name] = pool.submit(run_tool, argv, tool_limit, cap, None,
                                         'FFprobe' if name == 'ffprobe' else 'MediaInfo')
            else:
                jobs[name] = None
        results = {}
        for name in ('ffprobe', 'mediainfo'):
            future = jobs[name]
            results[name] = future.result() if future else ToolResult('missing')
            say(f'{"FFprobe" if name == "ffprobe" else "MediaInfo"}: {results[name].state}')
        ffprobe_text = (results['ffprobe'].out.decode('utf-8', 'replace')
                        if results['ffprobe'].state == 'done' else '')   # exactly as FFprobe printed it
        parsed = {}
        for name, label in (('ffprobe', 'FFprobe'), ('mediainfo', 'MediaInfo')):
            parsed[name], results[name] = parse_json(results[name], label)
        if parsed['ffprobe'] is not None and plan.get('after_ffprobe'):
            try:
                parsed['ffprobe'] = plan['after_ffprobe'](parsed['ffprobe'])
            except Exception:  # noqa: BLE001 - the restoration is a bonus; the plain FFprobe output stands
                pass
        texts = {}
        for name in ('mediainfoText', 'mediainfoFullText'):
            future = jobs[name]
            result = future.result() if future else None
            texts[name] = result.out.decode('utf-8', 'replace') if result is not None and result.state == 'done' else ''

    def states_now(ours_state=None):
        states = {}
        for name in ('ffprobe', 'mediainfo'):
            result = results[name]
            states[name] = {'state': result.state, 'seconds': result.seconds, 'message': result.message,
                            'version': versions.get(name, '')}
        states['ours'] = ours_state or {'state': 'running', 'seconds': None, 'message': '', 'version': ''}
        return states

    raw = {'mediainfoText': texts['mediainfoText'], 'mediainfoFullText': texts['mediainfoFullText'],
           'ffprobeText': ffprobe_text}
    model = properties_model.build_model(file=file_facts, ffprobe=parsed['ffprobe'], mediainfo=parsed['mediainfo'],
                                         states=states_now(), raw=raw, now=now, revision=1)
    emit(model)
    if parsed['ffprobe'] is None and parsed['mediainfo'] is None:
        return model
    # Our own checks, in parallel, each with its own limit, and one limit for all of them together.
    checks = []
    if plan.get('make_checks') and parsed['ffprobe'] is not None:
        try:
            checks = list(plan['make_checks'](parsed['ffprobe'], parsed['mediainfo']))
        except Exception:  # noqa: BLE001
            checks = []
    parts, notes, finished, state = [], [], 0, 'done'
    ours_started = time.monotonic()
    pool = ThreadPoolExecutor(max_workers=max(len(checks), 1))
    try:
        futures = [(name, limit, pool.submit(_timed, function)) for name, function, limit in checks]
        deadline = started + overall
        for name, limit, future in futures:
            wait = max(min(limit, deadline - time.monotonic()), 0.05)
            try:
                parts.append(future.result(timeout=wait))
                finished += 1
            except FutureTimeout:
                state = 'timedOut'
                notes.append(f'Our {name} check did not finish within {int(limit)} s.')
            except Exception as error:  # noqa: BLE001 - one check failing never stops the others
                if state == 'done':
                    state = 'failed'
                notes.append(f'Our {name} check failed: {str(error)[:200]}')
            say(f'our checks {finished} of {len(checks)}')
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        stop_all()
    ours_state = {'state': state, 'seconds': time.monotonic() - ours_started, 'message': ' '.join(notes),
                  'version': versions.get('ours', '')}
    if not checks:
        ours_state['state'] = 'notRun'
    final = properties_model.build_model(file=file_facts, ffprobe=parsed['ffprobe'], mediainfo=parsed['mediainfo'],
                                         ours=merge_ours(parts), states=states_now(ours_state), raw=raw, now=now, revision=2)
    emit(final)
    complete = all(results[n].state == 'done' for n in ('ffprobe', 'mediainfo')) and state == 'done'
    if folder and complete:
        try:
            write_json(folder, f'{key}.json', final)
            prune(folder, keep=[str(p) for p in revision_files])
        except (OSError, ValueError):
            pass
    return final



def _timed(function):
    return function()
