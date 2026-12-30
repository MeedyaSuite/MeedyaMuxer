# Subtitle files saved beside the film: their names and how they are put in place (D-554, D-555).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How it fits: while a job runs, the worker builds a private working folder "<name>.subtitles" holding the original picture
# subtitle files (numbered "03.en.sup"), the sing-along text files of a sing-along track, the text-recognition drafts, their review
# files and a manifest.json. Nothing in that folder is meant for the person to see. This module decides which of those files
# are the person's (the originals and the sing-along files, D-617) and gives them the name media players look for,
# "<video name>.<language>.<ending>", saved straight beside the video. The drafts, the review files and the manifest are
# working files: they are never published.
"""Which working-folder files are published beside the video, and under what names."""
# filecmp: tells whether two files hold the same bytes. https://docs.python.org/3/library/filecmp.html
import filecmp
# json: reads the working folder's manifest.json. https://docs.python.org/3/library/json.html
import json
# os: lexists (a name that is taken, even by a broken link). https://docs.python.org/3/library/os.html
import os
# re: file-name patterns. https://docs.python.org/3/library/re.html
import re
# shutil: copies files into a staging folder. https://docs.python.org/3/library/shutil.html
import shutil
# pathlib: file paths as objects. https://docs.python.org/3/library/pathlib.html
from pathlib import Path

# The language part of an exported file name "03.en.sup": the track number, the language code, the ending.
NUMBERED = re.compile(r'^\d+\.(?P<code>[A-Za-z0-9_-]+)\.(?P<ending>sup|mks|idx|sub)$')
# The part of a sing-along working file's name from ".singalong" on; only these endings are the person's (#768).
SINGALONG_PART = re.compile(r'\.singalong\.(?:ass|vtt|ttml|srt|json)|\.singalong-notes\.txt')


# The ending of the published sing-along notes. The notes only explain the other files, so a different file of that name never stops a
# job: it is kept and ours is left out (D-619).
NOTES = '.singalong-notes.md'


# How a skipped file is reported. The worker replaces this with its Run Log function. Input: one plain sentence.
def say(message):
    pass


# The manifest entries of the working folder, in track order. Input: folder. Output: a list of dicts; empty when there is no
# readable manifest.json. Never raises for a missing or damaged file (a damaged manifest means the file-name fallback is used).
def manifest_entries(folder):
    try:
        entries = json.loads((Path(folder) / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict) and isinstance(entry.get('file'), str)]


# The language code used in a published name. Input: a manifest entry. Output: letters, digits, "-" and "_" only ("und" when unknown).
# The code is the one already in the exported file's name ("03.es-419.sup" gives "es-419"); the entry's own language is the fallback.
def code_for(entry):
    found = NUMBERED.match(Path(entry['file']).name)
    code = found.group('code') if found else re.sub(r'[^A-Za-z0-9_-]', '_', str(entry.get('language') or ''))
    return code or 'und'


# Work out which files are published and what each is called. Inputs: folder (the working folder), video_name (the final video
# file name, such as "Film.mp4"). Output: a list of (source path, final file name) in a stable order: tracks in source order, and for a
# track the original first, then its .idx and .sub pair, then the crop-adjusted copy, then the sing-along files (their notes end in
# ".md", because Kodi and Infuse treat a ".txt" named after the video as a subtitle). Input "entries": a list of manifest entries to use
# instead of the folder's manifest.json (None, the usual case, reads the folder).
# Naming: "<video stem>.<code>.<ending>". Language codes are compared without regard to capitals. When one language has several tracks the second is "<stem>.<code>.2.<ending>", the third
# ".3." and so on; all files of one track share the number, so a VobSub pair always has the same stem. Only files that exist are listed.
def plan(folder, video_name, entries=None):
    folder = Path(folder)
    stem = Path(video_name).stem
    if entries is None:
        entries = manifest_entries(folder)
    else:
        entries = [entry for entry in entries if isinstance(entry, dict) and isinstance(entry.get('file'), str)]
    if not entries:
        # No manifest: the numbered files themselves are the tracks (grouped by number and language).
        groups = {}
        for path in sorted(folder.iterdir()) if folder.is_dir() else []:
            found = NUMBERED.match(path.name)
            if found and path.is_file():
                groups.setdefault(path.name.rsplit('.', 1)[0], []).append(path)
        entries = []
        for key, paths in groups.items():
            first = sorted(paths)[0]
            entry = {'file': first.name}
            for path in paths:
                if path.suffix == '.idx':
                    entry['vobsub_idx'] = path.name
                elif path.suffix == '.sub':
                    entry['vobsub_sub'] = path.name
            entries.append(entry)
    entries = sorted(enumerate(entries), key=lambda pair: (pair[1].get('source_stream_index', 10 ** 6), pair[0]))
    counts, result = {}, []
    # Final names (lower case) placed so far: two names that differ only in capitals are one name on many drives, so they must never repeat (D-555).
    placed_names = set()
    for _, entry in entries:
        code = code_for(entry)
        # Codes that differ only in capitals ("pt-BR" and "pt-br") are the same language: the second is numbered, not lost.
        counts[code.lower()] = counts.get(code.lower(), 0) + 1
        number = '' if counts[code.lower()] == 1 else f'.{counts[code.lower()]}'
        base = f'{stem}.{code}{number}'
        pieces = [(entry.get('file'), ''), (entry.get('vobsub_idx'), ''), (entry.get('vobsub_sub'), ''),
                  (entry.get('crop_adjusted'), '.crop-adjusted')]
        seen = set()
        for name, middle in pieces:
            if not isinstance(name, str) or not name or '/' in name or name.startswith('.') or name in seen:
                continue
            seen.add(name)
            path = folder / name
            if not path.is_file() or path.is_symlink():
                continue
            ending = path.suffix.lstrip('.').lower()
            if ending == 'sup' and middle:
                # The crop-adjusted file's own name ends ".crop-adjusted.sup".
                final = f'{base}{middle}.sup'
            else:
                final = f'{base}{middle}.{ending}'
            # A name made twice in one run would silently lose a track: say so instead.
            if final.lower() in placed_names:
                raise RuntimeError(f'Two subtitle tracks would both be saved as {final}. Nothing was saved.')
            placed_names.add(final.lower())
            result.append((path, final))
        listed = entry.get('singalong_files')
        for name in listed if isinstance(listed, list) else []:
            if not isinstance(name, str) or '/' in name or name.startswith('.') or name in seen:
                continue
            seen.add(name)
            # The part from ".singalong" on; anything else is not a file this app publishes.
            at = name.find('.singalong')
            part = name[at:] if at >= 0 else ''
            path = folder / name
            if not SINGALONG_PART.fullmatch(part) or not path.is_file() or path.is_symlink():
                continue
            final = base + part.replace('-notes.txt', '-notes.md')
            if final.lower() in placed_names:
                raise RuntimeError(f'Two subtitle tracks would both be saved as {final}. Nothing was saved.')
            placed_names.add(final.lower())
            result.append((path, final))
    return result


# How two files of the same name are compared (D-555). The default asks whether the bytes are equal. The worker replaces it with one that
# also treats two Matroska subtitle files (.mks) of one source track as the same when their codec set-up and every cue match, because two
# FFmpeg exports of one track can differ in bytes (a random file number and the time are written into each) although they hold the same cues.
# Input: two paths. Output: True when the files are the same subtitle.
def same_content(first, second):
    return filecmp.cmp(first, second, shallow=False)


# The names from a plan that are already taken by a DIFFERENT file beside the destination. Inputs: the plan, the destination folder. Output:
# a list of names. A file of the same name holding exactly the same bytes is not a clash: the same film saved as MP4 and as MOV into one
# folder shares one "<name>.en.sup", and it is already there (it is left as it is and never replaced).
def taken(files, directory):
    clashes = []
    for path, final in files:
        target = Path(directory) / final
        if not os.path.lexists(target) or final.endswith(NOTES):
            continue
        same = target.is_file() and not target.is_symlink() and same_content(path, target)
        if not same:
            clashes.append(final)
    return clashes


# Whether any subtitle file name of ours already sits beside the destination video: "<stem>.<code>[.N][.crop-adjusted].<ending>" for the
# originals, or a sing-along name such as "<stem>.<code>[.N].singalong.ass". A person's own "<stem>.en.srt" does not count.
# Used by a disc save, which would otherwise do all its work before finding the name taken. Input: the video's destination path.
# Output: True when such a file exists. An unreadable folder counts as False (the final publish still checks every name).
def exists_beside(destination):
    destination = Path(destination)
    stem = Path(destination.name).stem
    pattern = re.compile(re.escape(stem) + r'\.[A-Za-z0-9_-]+(?:\.\d+)?'
                         r'(?:(?:\.crop-adjusted)?\.(?:sup|mks|idx|sub)|\.singalong\.(?:ass|vtt|ttml|srt|json))$')
    try:
        return any(pattern.match(name) for name in os.listdir(destination.parent))
    except OSError:
        return False


# Copy the files of a plan into a staging folder under their final names (used while a library package is built). Inputs: folder,
# the staging folder, the video's file name. Output: the list of final names. Nothing in the working folder is changed.
def stage(folder, staging, video_name):
    names = []
    for path, final in plan(folder, video_name):
        shutil.copy2(path, Path(staging) / final)
        names.append(final)
    return names


# Put the files of a plan beside the destination video, never replacing a file. Inputs: folder (working folder), destination (the
# video's final path), publisher (a function (staged, final) that places one file without replacing, such as publish_file).
# Output: the list of paths published. See publish_files for the rules.
def publish(folder, destination, publisher):
    destination = Path(destination)
    return publish_files(plan(folder, destination.name), destination.parent, publisher)


# Put ready-named files into a folder, never replacing a file. Inputs: files (a list of (source path, final file name)), directory,
# publisher (as for publish). Output: the list of paths published. A name already taken by a DIFFERENT file raises RuntimeError
# before anything is placed; a name taken by a file with the same bytes is left as it is. If placing a file fails, the files placed
# so far are removed again and the error is raised again, so a plan is all or nothing.
def publish_files(files, directory, publisher):
    clash = taken(files, directory)
    if clash:
        raise RuntimeError(f'{clash[0]} already exists. Nothing was saved.')
    placed = []
    try:
        for path, final in files:
            target = Path(directory) / final
            # Already there with the same bytes (the same film saved under another ending): nothing to place. A different notes
            # file is kept as well, and said.
            if os.path.lexists(target):
                try:
                    differs = final.endswith(NOTES) and not filecmp.cmp(path, target, shallow=False)
                except OSError:
                    differs = True
                if differs:
                    say(f'{final} was already there and is different, so it was kept and the new sing-along notes were not saved.')
                continue
            publisher(path, target)
            placed.append(target)
    except BaseException:
        remove(placed)
        raise
    return placed


# Remove files this job placed (an undo). Input: paths. A file already gone is ignored; nothing else is touched.
def remove(paths):
    for path in paths:
        try:
            Path(path).unlink()
        except OSError:
            pass
