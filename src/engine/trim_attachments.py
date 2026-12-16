# Keep the attached files of an MKV (fonts, cover pictures, other files) through a trim (D-154, plan package T3).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the trim path in src/engine/remux_helper.py calls `strip` to make a copy of the source MKV with its attachments
# removed, checks with `same_packets` that the copy still holds every packet of the original, cuts that copy, and after the
# cut calls `restore` to put the attachments back and verify them. MKV attachments (https://www.matroska.org/technical/attachments.html)
# are files stored inside the container (fonts for subtitles, cover pictures); they have no timestamps, so cutting does not touch them.
# The programs used are mkvmerge (https://mkvtoolnix.download/doc/mkvmerge.html), mkvextract
# (https://mkvtoolnix.download/doc/mkvextract.html), mkvpropedit (https://mkvtoolnix.download/doc/mkvpropedit.html) and ffprobe
# (https://ffmpeg.org/ffprobe.html). Exit codes of the MKVToolNix programs: 0 is success, 1 is success with warnings, 2 is an error,
# which is why every check below is `returncode > 1`.
"""The one-clip cut refuses a file with attached files, as joins do. A trim of an MKV into an MKV goes round that: the
attachments are taken off a copy of the file before it is cut (MKVToolNix copies every track packet unchanged), and are
put back, byte for byte with their names, types, descriptions and identifiers, into the finished new file before it is
published. They are not timed, so a trim cannot affect them. Every attachment is checked after it is put back; a
difference stops the job and nothing is published."""
# hashlib.sha256 fingerprints attachment files and (via ffprobe) packet data (https://docs.python.org/3/library/hashlib.html).
import hashlib
# json parses mkvmerge's -J output (https://docs.python.org/3/library/json.html).
import json
# subprocess starts the MKVToolNix and ffprobe programs without a shell (https://docs.python.org/3/library/subprocess.html).
import subprocess
# time.monotonic is the clock for the progress-line interval, immune to the system clock changing (https://docs.python.org/3/library/time.html).
import time
# Path is used for names and for reading and creating files (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path


# Lists the attached files of an MKV. Inputs: mkvmerge is the program path, path the MKV. Output: list of dicts with id (mkvmerge's
# attachment number, used by mkvextract), name, MIME type, size in bytes, uid (the attachment's unique identifier, which
# players may use to match fonts) and description, in file order. Raises RuntimeError when mkvmerge cannot read the file
# (exit code above 1). json.loads can raise ValueError if the output is not JSON.
def listed(mkvmerge, path):
    """The attached files of an MKV: [{id, name, type, size, uid, description}] in file order."""
    # -J asks mkvmerge for identification as JSON; text=True returns str; no check=True because exit code 1 (warnings) is acceptable.
    result = subprocess.run([mkvmerge, '-J', str(path)], capture_output=True, text=True)
    # 2 means mkvmerge failed to read the file.
    if result.returncode > 1:
        # Plain-English message for the Run Log; only the file name is shown, not the full path.
        raise RuntimeError(f'{Path(path).name} could not be read by MKVToolNix to list its attached files.')
    # List comprehension that builds one dict per attachment from mkvmerge's JSON; missing keys fall back to empty values or None.
    return [{'id': item['id'], 'name': item.get('file_name', ''), 'type': item.get('content_type', ''),
             'size': item.get('size'), 'uid': item.get('properties', {}).get('uid'),
             'description': item.get('description', '')} for item in json.loads(result.stdout).get('attachments', [])]


# Makes a copy of an MKV with no attachments. Inputs: mkvmerge path, source MKV, destination path. Output: none (the file is written).
# Raises RuntimeError if mkvmerge fails or does not create the file. Every track, chapter and tag is copied unchanged because
# mkvmerge only remuxes; --no-attachments leaves the attachments out.
def strip(mkvmerge, source, destination):
    """A copy of an MKV without its attached files; every track, chapter and tag is copied unchanged."""
    # -o names the output; --no-attachments drops every attached file. Output is captured so a failure can be shown.
    result = subprocess.run([mkvmerge, '-o', str(destination), '--no-attachments', str(source)], capture_output=True,
                            text=True)
    # Exit code above 1 is a failure; also guard against "success" with no file written.
    if result.returncode > 1 or not Path(destination).is_file():
        # Message says nothing was changed; the last 300 characters of mkvmerge's output are appended to help diagnose.
        raise RuntimeError('MKVToolNix could not make a copy of the file without its attached files, so nothing was '
                           f'changed. {result.stdout.strip()[-300:]}')


# Extracts the attached files of an MKV to disk. Inputs: mkvextract path, source MKV, folder to write into, items (the dicts from
# `listed`). Output: {attachment id: Path of the extracted file}. Raises RuntimeError when mkvextract fails (exit code above 1).
# Files are named attachment-<id>, not by their stored names, so a hostile or odd stored name can never decide where a file is written.
def extract(mkvextract, source, folder, items):
    # Maps each attachment id to the file it will be written as.
    paths = {}
    # One entry per attachment.
    for item in items:
        # The file name uses only the numeric id.
        paths[item['id']] = Path(folder) / f'attachment-{item["id"]}'
    # Nothing to extract when there are no attachments (mkvextract would be given no ids).
    if paths:
        # mkvextract takes pairs 'ID:filename' after the keyword 'attachments'; the starred comprehension expands into separate arguments.
        result = subprocess.run([mkvextract, str(source), 'attachments',
                                 *[f'{number}:{path}' for number, path in paths.items()]], capture_output=True, text=True)
        # Exit code above 1 is an error.
        if result.returncode > 1:
            # Say so in plain words.
            raise RuntimeError('The attached files could not be read out of the original.')
    # Return the map (empty when there was nothing to extract).
    return paths


# SHA-256 hex digest of a whole file, read in 1 MiB blocks so that a large attachment is never held in memory whole.
def digest(path):
    # The running hash; each block read is added to it in order, which gives the same digest as hashing the whole file at once.
    total = hashlib.sha256()
    # Path() accepts str or Path; 'rb' reads the bytes unchanged.
    with Path(path).open('rb') as file:
        # The walrus operator reads a block and tests it in one step; an empty read means the end of the file.
        while block := file.read(1 << 20):
            # Add the block to the hash.
            total.update(block)
    # The hash as 64 hex characters.
    return total.hexdigest()


# Puts the original MKV's attachments into the new file and proves they arrived intact. Inputs: tools is the tuple
# (mkvmerge, mkvpropedit, mkvextract) program paths, original the source MKV, target the new MKV (edited in place by
# mkvpropedit), folder a scratch folder for the extracted copies. Output: the number of attachments restored (0 when the original had none).
# Raises RuntimeError if mkvpropedit fails or if any restored attachment differs from the original in name, type, size, uid,
# description or bytes, so the job stops before anything is published (D-154).
def restore(tools, original, target, folder):
    """Put the original's attached files into target, then check each one against the original. tools is
    (mkvmerge, mkvpropedit, mkvextract). Returns how many were put back."""
    # Unpack the three program paths.
    mkvmerge, mkvpropedit, mkvextract = tools
    # Attachments of the original, with their ids and metadata.
    items = listed(mkvmerge, original)
    # Nothing to restore.
    if not items:
        # Report that no attachment was restored.
        return 0
    # Write each attachment out of the original into the scratch folder.
    paths = extract(mkvextract, original, folder, items)
    # Start the mkvpropedit command line: the target file comes first, then the edit options.
    command = [mkvpropedit, str(target)]
    # One group of options per attachment.
    for item in items:
        # The options that describe an attached file come before the one that adds it.
        # Name and MIME type of this attachment.
        command += ['--attachment-name', item['name'], '--attachment-mime-type', item['type']]
        # Re-use the original unique identifier when it had one, so references to it stay valid.
        if item['uid']:
            # Add the uid option.
            command += ['--attachment-uid', str(item['uid'])]
        # Only when a description exists.
        if item['description']:
            # Add the description option.
            command += ['--attachment-description', item['description']]
        # Finally add the extracted file as the attachment; the options above apply to it.
        command += ['--add-attachment', str(paths[item['id']])]
    # One mkvpropedit run adds every attachment.
    result = subprocess.run(command, capture_output=True, text=True)
    # Exit code above 1 is a failure.
    if result.returncode > 1:
        # The message ends with the last 300 characters of mkvpropedit's output.
        raise RuntimeError(f'The attached files could not be put into the new file. {result.stdout.strip()[-300:]}')
    # Read the attachments back from the edited target.
    after = listed(mkvmerge, target)
    # A second scratch folder for the copies read back, so they do not overwrite the originals.
    copied = Path(folder) / 'after'
    # Create it; exist_ok avoids an error if it is already there.
    copied.mkdir(exist_ok=True)
    # Extract what the target now holds.
    again = extract(mkvextract, target, copied, after)
    # What was wanted: name, type, size, uid, description and a hash of the original's bytes, for each original attachment.
    wanted = [(item['name'], item['type'], item['size'], item['uid'], item['description'],
               digest(paths[item['id']])) for item in items]
    # What the target holds, in the same shape, with a hash of the bytes read back.
    got = [(item['name'], item['type'], item['size'], item['uid'], item['description'], digest(again[item['id']]))
           for item in after]
    # Comparing lists checks the order, the count and every field at once.
    if wanted != got:
        # Plain-English failure; nothing is published.
        raise RuntimeError('The attached files of the new file are not exactly the original\'s, so nothing was saved.')
    # Success: the number restored.
    return len(items)


# One millisecond tick, in milliseconds: Matroska keeps timestamps in whole milliseconds (at the default time scale), so a rewrite may shift a time by one.
TIMING_TICK = 1.0   # Matroska stores times in whole milliseconds; a rewrite may move a time by one of them
# How often (in seconds) the long packet comparison reports progress.
SAY_EVERY = 10.0    # seconds between progress lines


# Collects per-track "setup bytes" hashes. Inputs: ffprobe path and file. Output: {stream index: hash text (or '' when ffprobe gives none)}.
# Raises RuntimeError when ffprobe fails. Attachment streams are left out. The hash is of the codec's own extradata
# (for example the codec setup bytes of a track), which a remux must keep identical.
def track_facts(ffprobe, path):
    """{stream index: extradata hash} for the tracks that are not attached files (the codec's own setup bytes, such as
    Matroska CodecPrivate, which a rewrite must not change)."""
    # Ask for index, type and extradata hash per stream; -show_data_hash picks SHA-256; csv=p=0 prints plain comma-separated rows without the section name.
    result = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'stream=index,codec_type,extradata_hash',
                             '-show_data_hash', 'sha256', '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
    # Non-zero exit means ffprobe could not read the file.
    if result.returncode != 0:
        # Plain-English message.
        raise RuntimeError(f'{Path(path).name} could not be read.')
    # The result dict.
    facts = {}
    # One row per stream.
    for line in result.stdout.splitlines():
        # Split the row into fields.
        part = line.split(',')
        # Keep rows that start with a stream number and are not attachment streams (the codec type appears as a field).
        if len(part) >= 2 and part[0].isdigit() and 'attachment' not in part:
            # The hash is the last field when it looks like ffprobe's 'SHA256...' text, otherwise an empty string.
            facts[int(part[0])] = part[-1] if part[-1].startswith('SHA256') else ''
    # Hand the dict back.
    return facts


# Generator that streams every packet of a file from ONE ffprobe process. Inputs: ffprobe path, file, processes (a list the
# caller owns: the started process is appended so the caller can kill it if it stops reading early). Yields (stream index, [pts_time,
# dts_time, duration_time, size, flags, data hash]) as text fields. Raises RuntimeError at the end if ffprobe exits non-zero.
# Being a generator (https://docs.python.org/3/reference/expressions.html#yield-expressions) it never holds more than one line at a time.
# The check at the end only runs if the caller reads to the end.
def packet_lines(ffprobe, path, processes):
    """Every packet of the file, from ONE ffprobe: (stream index, [pts_time, dts_time, duration_time, size, flags, hash]).
    The process is recorded in processes so the caller can end it, and its exit code is checked at the end."""
    # Popen starts ffprobe without waiting; its output is read line by line from a pipe. Its error output is not captured.
    process = subprocess.Popen([ffprobe, '-v', 'error', '-show_entries',
                                'packet=stream_index,pts_time,dts_time,duration_time,size,flags,data_hash',
                                '-show_data_hash', 'sha256', '-of', 'csv=p=0', str(path)],
                               stdout=subprocess.PIPE, text=True)
    # Let the caller see (and later kill) this process.
    processes.append(process)
    # Read one packet line at a time as ffprobe prints it.
    for line in process.stdout:
        # Strip the newline and split the comma-separated fields.
        part = line.rstrip('\n').split(',')
        # Yield the stream index as a number and the remaining fields as a list; a missing field (ffprobe writes N/A) stays text.
        yield int(part[0]), part[1:]
    # After the last line, wait for ffprobe to finish and check its exit code.
    if process.wait() != 0:
        # Plain-English message.
        raise RuntimeError(f'{Path(path).name} could not be read packet by packet.')


# True when two time or duration values (text from ffprobe) are equal, or differ by no more than one millisecond tick.
# Inputs: one, other as text such as '1.234000' or 'N/A'. Non-numbers (N/A) are equal only when the text is identical.
def same_time(one, other):
    # Identical text (including 'N/A') is equal.
    if one == other:
        # Exactly equal.
        return True
    # Try to compare as numbers.
    try:
        # Difference in seconds times 1000 gives milliseconds; the 0.001 absorbs floating-point rounding at the exact tick boundary.
        return abs(float(one) - float(other)) * 1000 <= TIMING_TICK + 0.001
    # One of the values is not a number and the texts differ.
    except ValueError:
        # Different.
        return False


# True when two packet field lists match: the times (pts, dts, duration: the first three fields) within a tick, and the
# size, flags and data hash (the rest) exactly. Lists of different length never match.
def same_packet(one, other):
    # Same number of fields, and every time equal within a tick (zip pairs fields; [:3] takes the first three).
    return (len(one) == len(other) and all(same_time(a, b) for a, b in zip(one[:3], other[:3]))
            # And everything after the times (size, flags, hash) identical.
            and one[3:] == other[3:])


# Checks that the attachment-free copy holds exactly the original's packets. Inputs: ffprobe path, the two files, say (an optional
# function that takes a progress sentence). Output: True when they agree, False at the first difference. Raises RuntimeError if ffprobe fails to read a file.
# Side effects: starts two ffprobe processes and always ends them before returning.
def same_packets(ffprobe, original, copy, say=None):
    """True when the copy's tracks hold the original's packets: the same codec setup bytes, and for each track the same
    count, sizes, flags and bytes (hash), in order, with every time and duration equal or within one millisecond tick.
    Each file is read ONCE, by one ffprobe, and the two are compared as they stream, so a long file is read twice in all
    and never held in memory. say(text) is called now and then with how far the check has come."""
    # Setup-byte hashes of each file's tracks.
    before, after = track_facts(ffprobe, original), track_facts(ffprobe, copy)
    # Different number of tracks, or different setup bytes in track order: not the same.
    if len(before) != len(after) or [before[k] for k in sorted(before)] != [after[k] for k in sorted(after)]:
        # Different.
        return False
    # Position of each original stream number among the sorted tracks, so tracks can be matched by order even if their numbers differ.
    mine = {number: position for position, number in enumerate(sorted(before))}
    # The same for the copy.
    theirs = {number: position for position, number in enumerate(sorted(after))}
    # Per file, per track: packets read from one file that the other file has not yet reached.
    waiting = [[[] for _ in before], [[] for _ in after]]     # packets read from one file and not yet met in the other
    # processes collects the ffprobe processes; done counts compared packets; last is when a progress line was last said.
    processes, done, last = [], 0, time.monotonic()
    # One packet stream per file, each from a single ffprobe.
    streams = [packet_lines(ffprobe, original, processes), packet_lines(ffprobe, copy, processes)]
    # The two position maps, indexed by side (0 original, 1 copy).
    maps = (mine, theirs)
    # try/finally makes sure the ffprobe processes are ended however the loop leaves.
    try:
        # Whether each stream still has packets.
        live = [True, True]
        # Keep going while either file has more.
        while any(live):
            # Read one packet from each file in turn, so neither runs far ahead (this keeps memory small).
            for side in (0, 1):
                # Skip a side that has no more packets.
                if not live[side]:
                    # Move to the other side.
                    continue
                # Read the next packet from this side.
                try:
                    # Next packet, as stream number and fields.
                    number, packet = next(streams[side])
                # This side has no more packets.
                except StopIteration:
                    # Remember it and move on.
                    live[side] = False
                    # Move on to the other side.
                    continue
                # Ignore packets that belong to an unlisted track or an attached file.
                if number not in maps[side]:
                    continue                                   # a packet of an attached file or an unlisted track
                # Which track this packet belongs to, by position.
                position = maps[side][number]
                # Packets of this track waiting from the other file.
                other = waiting[1 - side][position]
                # The other file already reached this packet.
                if other:
                    # Put the pair in original, copy order and remove the waiting one from the front of the queue (first in, first out keeps packets in order).
                    one, two = (packet, other.pop(0)) if side == 0 else (other.pop(0), packet)
                    # A mismatch ends the check at once.
                    if not same_packet(one, two):
                        # Different.
                        return False
                    # One more packet pair compared.
                    done += 1
                    # Time to report?
                    if say and time.monotonic() - last >= SAY_EVERY:
                        # Say how far the check has got.
                        say(f'Checking that setting the attached files aside kept every packet: {done} packets compared.')
                        # Remember when the line was said.
                        last = time.monotonic()
                else:
                    # The other file has not got this far: park this packet until it does.
                    waiting[side][position].append(packet)
        # Equal only if nothing is left waiting on either side (otherwise one file has more packets than the other).
        return not any(waiting[0]) and not any(waiting[1])
    # Always runs, even after an early return False or an exception.
    finally:
        # Every ffprobe process started above.
        for process in processes:
            # Still running (an early exit stopped reading before the end).
            if process.poll() is None:
                # Stop it.
                process.kill()
            # Close the pipe and reap the process so no zombie is left.
            process.stdout.close()
            # wait() collects the exit status.
            process.wait()
