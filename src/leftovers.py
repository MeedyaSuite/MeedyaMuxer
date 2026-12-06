# Working folders left behind by a job that could not clean up (a crash, a force quit or a power cut).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Every folder job_control.staging makes carries a marker saying that the app made it, for what kind of job, by which
process, and what it holds; the worker keeps a lock on it for as long as it runs (D-147, #315).

A folder is cleared automatically only when its marker shows it holds nothing but copies and no process is using it.
Anything else is only offered, and moved to the Trash only when the person says so. A link is never followed, and
nothing without one of the app's own folder names is ever looked into.
"""
import json
import os
from pathlib import Path
import time

import job_control

# A folder without a marker (made by an earlier version) is only offered once it is this old.
UNMARKED_AGE = 24 * 3600


def size_of(path):
    """Bytes held, without following any link."""
    total = 0
    try:
        for entry in os.scandir(path):
            info = entry.stat(follow_symlinks=False)
            total += size_of(entry.path) if entry.is_dir(follow_symlinks=False) else info.st_size
    except OSError:
        pass
    return total


def describe(path, now=None):
    """What a working folder is, or None when the path is not one: not a real folder, not one of the app's names, or
    too young to judge when it has no marker."""
    path = Path(path)
    kind = next((prefix for prefix in job_control.KINDS if path.name.startswith(prefix)), None)
    if kind is None or path.is_symlink() or not path.is_dir():
        return None
    try:
        modified = os.lstat(path).st_mtime
    except OSError:
        return None
    marker = job_control.read_marker(path)
    if marker is None and (time.time() if now is None else now) - modified < UNMARKED_AGE:
        return None
    return {'path': str(path), 'name': path.name, 'job': job_control.KINDS[kind], 'bytes': size_of(path),
            'modified': modified, 'marked': marker is not None,
            'holds': marker.get('holds') if marker else None,
            'inUse': marker is not None and job_control.in_use(path, marker)}


def in_folder(parent):
    """The working folders directly inside a folder."""
    try:
        entries = sorted(os.scandir(parent), key=lambda entry: entry.name)
    except OSError:
        return []
    return [found for entry in entries if entry.is_dir(follow_symlinks=False)
            for found in [describe(entry.path)] if found]


def words(item):
    when = time.strftime('%d %b %Y %H:%M', time.localtime(item['modified']))
    size = item['bytes']
    amount = f'{size / 1e9:.1f} GB' if size >= 1e9 else f'{size / 1e6:.0f} MB'
    return f'{item["name"]} ({item["job"]}, {amount}, {when})'


def sweep(items, report):
    """Clear the folders that provably hold only copies, and return the others that no process is using."""
    offers = []
    for item in items:
        if item['inUse']:
            continue
        if item['marked'] and item['holds'] == job_control.COPIES:
            if job_control.remove_folder(item['path']):
                job_control.forget(item['path'])
                report(f'Removed the working folder of an interrupted job: {words(item)}. It held only copies.')
                continue
        why = (f'It may hold {item["holds"]}.' if item['marked'] and item['holds'] != job_control.COPIES
               else 'What it holds is not known.')
        report(f'Found a working folder of an interrupted job: {words(item)} in {Path(item["path"]).parent}. {why} '
               'Nothing was removed; the app offers to move it to the Trash.')
        offers.append(item)
    return offers


def announce(offers, say=None):
    if offers:
        (say or (lambda line: print(line, flush=True)))('MEEDYA_LEFTOVERS=' + json.dumps(offers))


def tidy(parent, report):
    """Before a job writes into a folder."""
    announce(sweep(in_folder(parent), report))


def at_start(report):
    """When the app starts: the folders it recorded as in progress."""
    found = []
    for path in job_control.recorded():
        item = describe(path, now=time.time() + UNMARKED_AGE)
        if item is None:
            job_control.forget(path)
        else:
            found.append(item)
    announce(sweep(found, report))


def move_to_trash(path, trasher):
    """Move one offered folder to the Trash, after looking again. trasher moves a path to the Trash."""
    item = describe(path, now=time.time() + UNMARKED_AGE)
    if item is None:
        raise ValueError('That is not one of the app\'s working folders, so it was left alone.')
    if item['inUse']:
        raise ValueError('A running job is using that folder, so it was left alone.')
    trasher(Path(item['path']))
    job_control.forget(item['path'])
    return item
