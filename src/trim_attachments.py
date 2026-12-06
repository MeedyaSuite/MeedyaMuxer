# Keep the attached files of an MKV (fonts, cover pictures, other files) through a trim (D-154, plan package T3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The one-clip cut refuses a file with attached files, as joins do. A trim of an MKV into an MKV goes round that: the
attachments are taken off a copy of the file before it is cut (MKVToolNix copies every track packet unchanged), and are
put back, byte for byte with their names, types, descriptions and identifiers, into the finished new file before it is
published. They are not timed, so a trim cannot affect them. Every attachment is checked after it is put back; a
difference stops the job and nothing is published."""
import hashlib
import json
import subprocess
from pathlib import Path


def listed(mkvmerge, path):
    """The attached files of an MKV: [{id, name, type, size, uid, description}] in file order."""
    result = subprocess.run([mkvmerge, '-J', str(path)], capture_output=True, text=True)
    if result.returncode > 1:
        raise RuntimeError(f'{Path(path).name} could not be read by MKVToolNix to list its attached files.')
    return [{'id': item['id'], 'name': item.get('file_name', ''), 'type': item.get('content_type', ''),
             'size': item.get('size'), 'uid': item.get('properties', {}).get('uid'),
             'description': item.get('description', '')} for item in json.loads(result.stdout).get('attachments', [])]


def strip(mkvmerge, source, destination):
    """A copy of an MKV without its attached files; every track, chapter and tag is copied unchanged."""
    result = subprocess.run([mkvmerge, '-o', str(destination), '--no-attachments', str(source)], capture_output=True,
                            text=True)
    if result.returncode > 1 or not Path(destination).is_file():
        raise RuntimeError('MKVToolNix could not make a copy of the file without its attached files, so nothing was '
                           f'changed. {result.stdout.strip()[-300:]}')


def extract(mkvextract, source, folder, items):
    paths = {}
    for item in items:
        paths[item['id']] = Path(folder) / f'attachment-{item["id"]}'
    if paths:
        result = subprocess.run([mkvextract, str(source), 'attachments',
                                 *[f'{number}:{path}' for number, path in paths.items()]], capture_output=True, text=True)
        if result.returncode > 1:
            raise RuntimeError('The attached files could not be read out of the original.')
    return paths


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def restore(tools, original, target, folder):
    """Put the original's attached files into target, then check each one against the original. tools is
    (mkvmerge, mkvpropedit, mkvextract). Returns how many were put back."""
    mkvmerge, mkvpropedit, mkvextract = tools
    items = listed(mkvmerge, original)
    if not items:
        return 0
    paths = extract(mkvextract, original, folder, items)
    command = [mkvpropedit, str(target)]
    for item in items:
        # The options that describe an attached file come before the one that adds it.
        command += ['--attachment-name', item['name'], '--attachment-mime-type', item['type']]
        if item['uid']:
            command += ['--attachment-uid', str(item['uid'])]
        if item['description']:
            command += ['--attachment-description', item['description']]
        command += ['--add-attachment', str(paths[item['id']])]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode > 1:
        raise RuntimeError(f'The attached files could not be put into the new file. {result.stdout.strip()[-300:]}')
    after = listed(mkvmerge, target)
    copied = Path(folder) / 'after'
    copied.mkdir(exist_ok=True)
    again = extract(mkvextract, target, copied, after)
    wanted = [(item['name'], item['type'], item['size'], item['uid'], item['description'],
               digest(paths[item['id']])) for item in items]
    got = [(item['name'], item['type'], item['size'], item['uid'], item['description'], digest(again[item['id']]))
           for item in after]
    if wanted != got:
        raise RuntimeError('The attached files of the new file are not exactly the original\'s, so nothing was saved.')
    return len(items)
