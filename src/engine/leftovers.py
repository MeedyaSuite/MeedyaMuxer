# Working folders left behind by a job that could not clean up (a crash, a force quit or a power cut).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: job_control.staging() creates scratch folders (named from the KINDS table) next to the output, and
# writes a marker file in each saying what made it and what it holds. If a job dies without cleaning up, this
# module finds those folders again. remux_helper.py calls tidy(parent, report) before a job writes into a folder and
# at_start(report) when the app starts; it prints a MEEDYA_LEFTOVERS=<json> line that the Swift app reads to offer
# the Trash. move_to_trash(path, trasher) is the later step when the person agrees. Nothing is ever deleted here
# except folders the marker proves hold only copies (job_control.COPIES).
"""Every folder job_control.staging makes carries a marker saying that the app made it, for what kind of job, by which
process, and what it holds; the worker keeps a lock on it for as long as it runs (D-147, #315).

A folder is cleared automatically only when its marker shows it holds nothing but copies and no process is using it.
Anything else is only offered, and moved to the Trash only when the person says so. A link is never followed, and
nothing without one of the app's own folder names is ever looked into.
"""
# json: builds the MEEDYA_LEFTOVERS line (https://docs.python.org/3/library/json.html).
import json
# os: scandir and lstat, which let us look at links without following them (https://docs.python.org/3/library/os.html).
import os
# pathlib: file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# time: the clock, and the date format for messages (https://docs.python.org/3/library/time.html).
import time

# job_control owns the working-folder names (KINDS), markers, locks, removal and the recorded-folder list.
import job_control

# A folder without a marker (made by an earlier version) is only offered once it is this old.
# 24 hours in seconds. An old unmarked folder may be a leftover; a young one may belong to a job that is still
# starting, so it is not touched or offered.
UNMARKED_AGE = 24 * 3600


# Add up the size of a folder tree without ever following a link (so a link cannot send the count elsewhere).
# Input: path (str or Path). Output: total bytes of the files below it; unreadable parts count as 0.
def size_of(path):
    """Bytes held, without following any link."""
    # Running total in bytes.
    total = 0
    # Any file-system error (permissions, a folder that vanished while counting) just stops the count there.
    try:
        # scandir lists the folder cheaply, giving each entry its type without extra calls.
        for entry in os.scandir(path):
            # stat of the entry itself; follow_symlinks=False measures a link, not what it points at.
            info = entry.stat(follow_symlinks=False)
            # Recurse into real folders; for files and links add their own size. Links are never followed.
            total += size_of(entry.path) if entry.is_dir(follow_symlinks=False) else info.st_size
    # Return what was counted so far; an approximate size is fine for display.
    except OSError:
        # Ignore the error; the total counted so far is used.
        pass
    # The size counted in bytes.
    return total


# Decide whether a path is one of the app's working folders and gather what the app needs to show about it.
# Inputs: path; now (a clock time in seconds, only for tests and for at_start, which passes a time far enough ahead
# that unmarked folders count as old). Output: a dict with path, name, job (human label), bytes, modified (seconds),
# marked (has a valid marker), holds (marker text or None) and inUse (a process still holds it); or None.
# Safety: only names that start with a known prefix are looked at, and a link is never treated as a folder.
def describe(path, now=None):
    """What a working folder is, or None when the path is not one: not a real folder, not one of the app's names, or
    too young to judge when it has no marker."""
    # Accept strings or Paths.
    path = Path(path)
    # The first KINDS prefix that the folder name starts with, or None. Names without such a prefix are never touched.
    kind = next((prefix for prefix in job_control.KINDS if path.name.startswith(prefix)), None)
    # Refuse unknown names, links (which could point at a real folder elsewhere) and plain files.
    if kind is None or path.is_symlink() or not path.is_dir():
        # Not a working folder.
        return None
    # lstat can fail if the folder vanished or cannot be read.
    try:
        # Last-modified time of the folder itself, without following a link.
        modified = os.lstat(path).st_mtime
    # Treat an unreadable folder as not a working folder.
    except OSError:
        # Nothing to describe.
        return None
    # The marker the app wrote when it made the folder; None for older versions' folders or a tampered one.
    marker = job_control.read_marker(path)
    # No marker and recently changed: it could belong to a job running right now, so do not report it.
    if marker is None and (time.time() if now is None else now) - modified < UNMARKED_AGE:
        # Too young to judge.
        return None
    # Everything the Swift side needs, as plain JSON-friendly values.
    return {'path': str(path), 'name': path.name, 'job': job_control.KINDS[kind], 'bytes': size_of(path),
            'modified': modified, 'marked': marker is not None,
            'holds': marker.get('holds') if marker else None,
            # With another copy of the app open (MEEDYA_OTHER_COPIES=1, D-326), a folder with no marker may belong to
            # that copy's running job (a drive can refuse the marker and lock), so it counts as in use.
            'inUse': (job_control.in_use(path, marker) if marker is not None
                      else os.environ.get('MEEDYA_OTHER_COPIES') == '1')}


# Find the working folders sitting directly inside one folder (not deeper).
# Input: parent, usually the output folder. Output: a list of describe() dicts sorted by folder name; [] if the
# folder cannot be listed.
def in_folder(parent):
    """The working folders directly inside a folder."""
    # Listing can fail if the folder is missing or unreadable; then there is nothing to find.
    try:
        # Sorted by name so messages and tests come out in a stable order.
        entries = sorted(os.scandir(parent), key=lambda entry: entry.name)
    # Missing or unreadable folder.
    except OSError:
        # Nothing to report.
        return []
    # Keep real folders only (links are skipped), describe each one, and drop the ones that describe() rejects (None).
    # "for found in [describe(...)]" is a trick to name the result once so the "if found" test can reuse it.
    return [found for entry in entries if entry.is_dir(follow_symlinks=False)
            for found in [describe(entry.path)] if found]


# One-line plain description of a working folder for messages, for example
# ".meedya-job-x (Remux, 12 MB, 03 Dec 2026 10:15)". Input: a describe() dict. Output: the text.
def words(item):
    # Local time in day, month name, year, 24-hour clock form.
    when = time.strftime('%d %b %Y %H:%M', time.localtime(item['modified']))
    # Folder size in bytes.
    size = item['bytes']
    # Decimal units (1 GB = 1e9 bytes), whole MB below a gigabyte so small sizes stay short.
    amount = f'{size / 1e9:.1f} GB' if size >= 1e9 else f'{size / 1e6:.0f} MB'
    # The finished sentence fragment.
    return f'{item["name"]} ({item["job"]}, {amount}, {when})'


# Clear what is provably safe to clear and list the rest. Inputs: items (describe() dicts) and report (a function
# taking one text line, which the app shows as progress). Output: the list of folders that were left alone and should
# be offered to the person. Side effect: removes folders marked as holding only copies, and forgets them in
# job_control's record. A folder used by a running process is never touched and not offered (D-147).
def sweep(items, report):
    """Clear the folders that provably hold only copies, and return the others that no process is using."""
    # Folders to offer to the person.
    offers = []
    # Look at each candidate in turn.
    for item in items:
        # A live process holds it (lock or running creator): leave it completely alone.
        if item['inUse']:
            # Skip to the next folder.
            continue
        # Only a valid marker that says "only copies" allows automatic removal; originals or finished files never qualify.
        if item['marked'] and item['holds'] == job_control.COPIES:
            # remove_folder deletes the tree and returns True on success.
            if job_control.remove_folder(item['path']):
                # Drop it from the list of recorded in-progress folders so it is not found again.
                job_control.forget(item['path'])
                # Tell the person what happened.
                report(f'Removed the working folder of an interrupted job: {words(item)}. It held only copies.')
                # Done with this one.
                continue
        # A folder marked as holding only copies whose removal failed: the marker does say what it holds, and part of it may already be gone (#440).
        if item['marked'] and item['holds'] == job_control.COPIES:
            # Say what happened and what the app does next.
            report(f'Could not remove the working folder of an interrupted job: {words(item)} in {Path(item["path"]).parent}. '
                   'It holds only copies; part of it may already be gone. The app offers to move the rest to the Trash.')
        # Every other folder was never touched: say why, then that nothing was removed.
        else:
            # The marker names what it may hold, or the contents are unknown.
            why = (f'It may hold {item["holds"]}.' if item['marked'] else 'What it holds is not known.')
            # Say where it is and that nothing was removed.
            report(f'Found a working folder of an interrupted job: {words(item)} in {Path(item["path"]).parent}. {why} '
                   'Nothing was removed; the app offers to move it to the Trash.')
        # Pass it up so the app can offer to move it to the Trash.
        offers.append(item)
    # The folders still waiting for the person's decision.
    return offers


# Send the list of offered folders to the app. Input: offers (list from sweep); say (a function taking one line,
# default prints it with flush so the app sees it at once). Output: nothing; prints one
# MEEDYA_LEFTOVERS=<json list> line only when the list is not empty.
def announce(offers, say=None):
    # Stay silent when there is nothing to offer.
    if offers:
        # say or a default print function (lambda = a small unnamed function).
        (say or (lambda line: print(line, flush=True)))('MEEDYA_LEFTOVERS=' + json.dumps(offers))


# Say which hidden originals a failed "Fix streaming layout" swap left in a folder (D-609). Such a file is the only copy of a film
# when the swap could not be undone, so it is only ever reported, never removed, moved or offered for the Trash, and nothing
# here deletes a finished copy beside it. Inputs: folder, report. Output: the number found.
def report_hidden_originals(folder, report):
    """Name every hidden original in the folder and what to rename it back to; delete nothing."""
    # layout_repair owns the hidden name (loaded here, not at the top, so the other jobs do not load it).
    import layout_repair
    # The ones found.
    found = layout_repair.hidden_originals(folder)
    # Each one, in plain words.
    for hidden, real in found:
        # Where and what to do.
        report(layout_repair.hidden_words(hidden, real, folder) + '. Nothing was removed.')
    # How many.
    return len(found)


# Look in the folder a job is about to write into, clear provable copies and announce the rest. Inputs: parent, report.
def tidy(parent, report):
    """Before a job writes into a folder."""
    # A hidden original of an earlier layout fix is named first (D-609).
    report_hidden_originals(parent, report)
    # Find, sweep, then announce.
    announce(sweep(in_folder(parent), report))


# Startup check using the registry of folders that jobs recorded while running (job_control.recorded). Input: report.
# Side effects: forgets recorded paths that no longer exist, may remove copy-only folders, and may announce offers.
def at_start(report):
    """When the app starts: the folders it recorded as in progress."""
    # Folders that still exist and are the app's.
    found = []
    # Every folder some earlier job said it was using.
    for path in job_control.recorded():
        # now is pushed forward by UNMARKED_AGE: a recorded folder is known to be the app's, so the "too young" rule is skipped.
        item = describe(path, now=time.time() + UNMARKED_AGE)
        # Gone, renamed or no longer a valid working folder.
        if item is None:
            # Remove the stale entry from the registry.
            job_control.forget(path)
        # Still there: keep it for sweeping.
        else:
            # Add to the candidates.
            found.append(item)
    # A hidden original beside a recorded working folder is named too (D-609); each folder once.
    for folder in sorted({str(Path(item['path']).parent) for item in found}):
        # Named, never touched.
        report_hidden_originals(folder, report)
    # Sweep the survivors and announce those that need the person.
    announce(sweep(found, report))


# Carry out the person's "move to Trash" answer for one offered folder. Inputs: path (the offered folder) and
# trasher (a function that moves a Path to the Trash; the caller supplies it, tests use a stand-in). Output: the
# describe() dict of the moved folder. Raises ValueError when the path is not a working folder or a job uses it.
def move_to_trash(path, trasher):
    """Move one offered folder to the Trash, after looking again. trasher moves a path to the Trash."""
    # Look again, because time has passed since it was offered; the same age rule as at_start.
    item = describe(path, now=time.time() + UNMARKED_AGE)
    # Refuse anything that is not one of the app's folders.
    if item is None:
        # Nothing is moved.
        raise ValueError('That is not one of the app\'s working folders, so it was left alone.')
    # A job started using it since the offer.
    if item['inUse']:
        # Refuse; nothing is moved.
        raise ValueError('A running job is using that folder, so it was left alone.')
    # Do the move (reversible: the Trash keeps it).
    trasher(Path(item['path']))
    # It is no longer in progress, so drop it from the registry.
    job_control.forget(item['path'])
    # Let the caller report which folder was moved.
    return item
