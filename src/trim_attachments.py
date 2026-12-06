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
import time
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


TIMING_TICK = 1.0   # Matroska stores times in whole milliseconds; a rewrite may move a time by one of them
SAY_EVERY = 10.0    # seconds between progress lines


def track_facts(ffprobe, path):
    """{stream index: extradata hash} for the tracks that are not attached files (the codec's own setup bytes, such as
    Matroska CodecPrivate, which a rewrite must not change)."""
    result = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'stream=index,codec_type,extradata_hash',
                             '-show_data_hash', 'sha256', '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f'{Path(path).name} could not be read.')
    facts = {}
    for line in result.stdout.splitlines():
        part = line.split(',')
        if len(part) >= 2 and part[0].isdigit() and 'attachment' not in part:
            facts[int(part[0])] = part[-1] if part[-1].startswith('SHA256') else ''
    return facts


def packet_lines(ffprobe, path, processes):
    """Every packet of the file, from ONE ffprobe: (stream index, [pts_time, dts_time, duration_time, size, flags, hash]).
    The process is recorded in processes so the caller can end it, and its exit code is checked at the end."""
    process = subprocess.Popen([ffprobe, '-v', 'error', '-show_entries',
                                'packet=stream_index,pts_time,dts_time,duration_time,size,flags,data_hash',
                                '-show_data_hash', 'sha256', '-of', 'csv=p=0', str(path)],
                               stdout=subprocess.PIPE, text=True)
    processes.append(process)
    for line in process.stdout:
        part = line.rstrip('\n').split(',')
        yield int(part[0]), part[1:]
    if process.wait() != 0:
        raise RuntimeError(f'{Path(path).name} could not be read packet by packet.')


def same_time(one, other):
    if one == other:
        return True
    try:
        return abs(float(one) - float(other)) * 1000 <= TIMING_TICK + 0.001
    except ValueError:
        return False


def same_packet(one, other):
    return (len(one) == len(other) and all(same_time(a, b) for a, b in zip(one[:3], other[:3]))
            and one[3:] == other[3:])


def same_packets(ffprobe, original, copy, say=None):
    """True when the copy's tracks hold the original's packets: the same codec setup bytes, and for each track the same
    count, sizes, flags and bytes (hash), in order, with every time and duration equal or within one millisecond tick.
    Each file is read ONCE, by one ffprobe, and the two are compared as they stream, so a long file is read twice in all
    and never held in memory. say(text) is called now and then with how far the check has come."""
    before, after = track_facts(ffprobe, original), track_facts(ffprobe, copy)
    if len(before) != len(after) or [before[k] for k in sorted(before)] != [after[k] for k in sorted(after)]:
        return False
    mine = {number: position for position, number in enumerate(sorted(before))}
    theirs = {number: position for position, number in enumerate(sorted(after))}
    waiting = [[[] for _ in before], [[] for _ in after]]     # packets read from one file and not yet met in the other
    processes, done, last = [], 0, time.monotonic()
    streams = [packet_lines(ffprobe, original, processes), packet_lines(ffprobe, copy, processes)]
    maps = (mine, theirs)
    try:
        live = [True, True]
        while any(live):
            for side in (0, 1):
                if not live[side]:
                    continue
                try:
                    number, packet = next(streams[side])
                except StopIteration:
                    live[side] = False
                    continue
                if number not in maps[side]:
                    continue                                   # a packet of an attached file or an unlisted track
                position = maps[side][number]
                other = waiting[1 - side][position]
                if other:
                    one, two = (packet, other.pop(0)) if side == 0 else (other.pop(0), packet)
                    if not same_packet(one, two):
                        return False
                    done += 1
                    if say and time.monotonic() - last >= SAY_EVERY:
                        say(f'Checking that setting the attached files aside kept every packet: {done} packets compared.')
                        last = time.monotonic()
                else:
                    waiting[side][position].append(packet)
        return not any(waiting[0]) and not any(waiting[1])
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.stdout.close()
            process.wait()
