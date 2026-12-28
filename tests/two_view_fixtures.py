# Test helpers for 3D (two-view, MV-HEVC) video: a generated file, a version that looks like the owner's file, and box-level tools.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fixtures for the 3D remuxing work (issue #448, plan D-287). Nothing here holds, or is cut from, a copyrighted film:
make_two_view builds a tiny file from flat grey pictures with the Mac's own MV-HEVC encoder, like_owner_file changes its
boxes to look like a Dolby Vision profile 20 file with two picture descriptions, and slice_sample cuts a short slice out of
a real file that the person running the tests names in MEEDYA_3D_SAMPLE (the slice goes to a temporary folder and is never
kept). build_mp4 writes small hand-made files with a chosen box tree, for logic tests that need no encoder."""
# How it fits the project: tests/test_two_view_fixtures.py proves these fixtures are what they claim; the P1 to P6 test
# modules of the 3D work import them. The Swift programs are built with swiftc like the helper in
# tests/test_apple_copy_details.py, and a missing swiftc, a failed build or a Mac without an MV-HEVC encoder raises
# unittest.SkipTest with the reason, so a test never passes silently without having looked at anything.
# Standard-library imports: os (environment), struct (the big-endian numbers in boxes), subprocess (compiler and generator), sys (import path), unittest (SkipTest), pathlib (paths), shutil (finding swiftc).
import os
# struct packs and unpacks the big-endian numbers inside boxes.
import struct
# subprocess runs the compiler and the generator.
import subprocess
# sys.path is extended so the project's modules can be imported.
import sys
# unittest supplies SkipTest, which ends a test as skipped with a stated reason.
import unittest
# Path is the file path type.
from pathlib import Path
# shutil.which finds the Swift compiler on PATH.
import shutil

# The repository root, two levels above this file's folder.
ROOT = Path(__file__).resolve().parents[1]
# The source folder of the project sits next to the tests folder; the box helpers live there.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import library_metadata as lib  # noqa: E402
import picture_shapes  # noqa: E402

# Path of the Swift compiler, or None; Swift-based fixtures are skipped without it.
SWIFTC = shutil.which('swiftc')
# The environment variable that names a real 3D file on this machine (never in the repository).
SAMPLE_VARIABLE = 'MEEDYA_3D_SAMPLE'
# The 24-byte Dolby Vision configuration box payload of the owner's file: version 3.0, profile 20, level 8, flags 0.
DVVC = bytes.fromhex('030028450000000000000000000000000000000000000000')
# The payload of a 'must' box that says the 'eyes' box is required: version and flags, then the box name it requires.
MUST = bytes.fromhex('0000000065796573')
# The clean aperture heights of the two picture descriptions. The owner's film has 2076 and 1600 on a much larger picture; the
# generated picture is 320 by 180, so two similar shapes are used (172 and 134), because an aperture larger than the
# picture is ignored by AVFoundation and would leave nothing to check. The picture width stays whole.
APERTURE_HEIGHTS = (172, 134)


# Compile one Swift file with swiftc -O into a program. Input: the source path, the program path, and whether to add -parse-as-library (for a file with an @main type and no top-level code). Raises unittest.SkipTest when swiftc is missing or the build fails, because a machine problem is not a code fault.
def build_swift(source, program, library):
    # No compiler: skip with the reason.
    if not SWIFTC:
        # The test is skipped, not failed.
        raise unittest.SkipTest('swiftc is not installed')
    # The compile command: optimise, add the library flag when asked, name the output.
    command = [SWIFTC, '-O', *(('-parse-as-library',) if library else ()), str(source), '-o', str(program)]
    # Run it in the program's folder so build files stay in the scratch area.
    result = subprocess.run(command, capture_output=True, text=True, cwd=program.parent)
    # A non-zero status means the build failed.
    if result.returncode:
        # Skip with the end of the compiler's message, because a missing SDK is not the code's fault.
        raise unittest.SkipTest(f'{source.name} did not build: {result.stderr[-300:]}')
    # The program path, for chaining.
    return program


# Build the MV-HEVC generator (tests/mv_hevc_fixture.swift) into a folder. Output: the path of the program.
def build_generator(folder):
    # The generator has an @main type, so it is built as a library-style file.
    return build_swift(ROOT / 'tests' / 'mv_hevc_fixture.swift', Path(folder) / 'mv_hevc_fixture', True)


# Build the AVFoundation checker (tools/stereocheck.swift) into a folder. Output: the path of the program.
def build_stereocheck(folder):
    # The checker has top-level code, so it is built as an ordinary program.
    return build_swift(ROOT / 'tools' / 'stereocheck.swift', Path(folder) / 'stereocheck', False)


# Run the generator to write a two-view file. Input: the generator program, the output path (.mp4 or .mov), the number of pictures, and whether to include the sound track and the metadata track. Raises unittest.SkipTest when this Mac has no MV-HEVC encoder (exit code 2 of the generator) and RuntimeError for any other failure.
def make_two_view(helper, path, pictures=24, audio=True, meta=True):
    # The command line: program, output, picture count, then the flags that leave a track out.
    command = [str(helper), str(path), str(pictures)] + ([] if audio else ['--no-audio']) + ([] if meta else ['--no-meta'])
    # Run it and keep its messages.
    for attempt in range(3):
        result = subprocess.run(command, capture_output=True, text=True, timeout=240)
        # Exit code 4 means Apple's writer stopped taking data, which a busy Mac does now and then (seen in full-suite
        # runs only); it says nothing about the app, so the file is simply made again.
        if result.returncode != 4:
            break
    # Exit code 2 is the generator's way of saying the encoder is not available here.
    if result.returncode == 2:
        # Skip with the generator's own words.
        raise unittest.SkipTest('this Mac cannot encode MV-HEVC: ' + (result.stdout + result.stderr).strip()[-200:])
    # Any other non-zero code is a real fault of the fixture.
    if result.returncode:
        # Fail loudly with what it said.
        raise RuntimeError(f'the generator failed with {result.returncode}: {(result.stdout + result.stderr).strip()[-300:]}')
    # The path, for chaining.
    return Path(path)


# Rewrite the movie index (the 'moov' box) of a file whose index is the last box, in place. Input: the path and a function that takes the index's child (type, payload) list and returns the new list. Raises ValueError when the index is not at the end, because growing it would then overwrite the media data.
def edit_index(path, change):
    # Open for reading and writing without truncating.
    with Path(path).open('r+b') as file:
        # Find the index, whether it ends the file, and its children.
        offset, at_end, movie = lib.mp4_movie_index(file)
        # Only a last box can grow safely.
        if not at_end:
            # Refuse, naming the file.
            raise ValueError(f'{Path(path).name}: the movie index is not at the end of the file')
        # The caller decides what changes.
        changed = change(movie)
        # Go back to where the old index began.
        file.seek(offset)
        # Write the new index over it.
        file.write(lib.box(b'moov', lib.encode_boxes(changed)))
        # Cut off whatever is left of the old, longer index.
        file.truncate()


# Replace the sample table of one track with a new list of boxes, keeping every other box. Input: the track's child boxes and the new sample table children. Output: the new child list of the track.
def with_sample_table(children, stbl):
    # The result.
    rebuilt = []
    # Every child of the track, in order.
    for name, body in children:
        # Only the media box changes.
        if name == b'mdia':
            # Its children, with the media information box swapped.
            media = []
            # Each child of the media box.
            for inner, content in lib.atoms(body):
                # Only the media information box holds the sample table.
                if inner == b'minf':
                    # Replace 'stbl' inside it.
                    content = lib.encode_boxes([(key, lib.encode_boxes(stbl) if key == b'stbl' else part)
                                                for key, part in lib.atoms(content)])
                # Keep the box, changed or not.
                media.append((inner, content))
            # Re-encode the media box.
            body = lib.encode_boxes(media)
        # Keep the child, changed or not.
        rebuilt.append((name, body))
    # The new children.
    return rebuilt


# Give one video sample entry the look of the owner's file. Input: the entry payload, the clean aperture height, and the picture width. Output: the new payload (type renaming is done by the caller).
def owner_entry(payload, height, width):
    # The first 78 bytes are the fixed picture fields; boxes follow.
    head, boxes = payload[:78], list(lib.atoms(payload[78:]))
    # The new box list.
    result = []
    # Each box of the entry.
    for name, body in boxes:
        # The 3D view box: add 'must' first, and set 'stri' (eye flags) to zero as the owner's file has it.
        if name == b'vexu':
            # Its children, with the eye box's flag byte cleared.
            kids = [(b'must', MUST)]
            # Each child of 'vexu'.
            for kid, content in lib.atoms(body):
                # The eye box holds the 'stri' box whose last byte is the flag value.
                if kid == b'eyes':
                    # Rebuild it with the flag byte set to zero.
                    content = lib.encode_boxes([(inner, part[:-1] + b'\x00') for inner, part in lib.atoms(content)])
                # Keep the child.
                kids.append((kid, content))
            # The clean aperture goes just before 'vexu': width and height as whole-number fractions, no offset.
            result.append((b'clap', struct.pack('>IIIIiIiI', width, 1, height, 1, 0, 1, 0, 1)))
            # The new 'vexu'.
            body = lib.encode_boxes(kids)
        # Keep the box.
        result.append((name, body))
    # The Dolby Vision configuration box ends the entry.
    result.append((b'dvvC', DVVC))
    # Fixed fields and the new boxes.
    return head + lib.encode_boxes(result)


# Change a generated two-view file so its video track looks like the owner's: entry type dvh1 with a dvvC box (Dolby Vision profile 20), 'must' in vexu with eye flags 0, two sample entries whose clean apertures are APERTURE_HEIGHTS high, and the second half of the pictures using entry 2 starting at a sync picture. The movie index must be at the end of the file. Input: the path. Output: the number of the first picture that uses entry 2 (counted from 0).
def like_owner_file(path):
    # Where the second description starts, reported to the caller.
    started = []

    # The change to the movie index.
    def change(movie):
        # The result list.
        out = []
        # Whether the video track has been done (only the first track is changed).
        done = False
        # Each child of the index.
        for kind, payload in movie:
            # Only the first track with the 'vide' handler is changed.
            if kind == b'trak' and not done and dict(lib.atoms(dict(lib.atoms(payload))[b'mdia']))[b'hdlr'][8:12] == b'vide':
                # The track's children and its sample table.
                children = list(lib.atoms(payload))
                # The sample table children, as a list.
                stbl = picture_shapes._tables(children)[1]
                # Offsets, sizes, entry numbers and the entries.
                offsets, sizes, _, entries = picture_shapes.sample_table(stbl)
                # The picture width, from the first fixed field of the entry (bytes 24 to 26 of the payload).
                width = struct.unpack_from('>H', entries[0][1], 24)[0]
                # The sync picture numbers (counted from 1) from 'stss'.
                sync = struct.unpack_from(f'>{struct.unpack_from(">I", dict(stbl)[b"stss"], 4)[0]}I', dict(stbl)[b'stss'], 8)
                # The first sync picture in the second half is where entry 2 starts (counted from 0).
                second = next((number - 1 for number in sync if number - 1 >= len(sizes) // 2), None)
                # A file with no such picture cannot be switched.
                if second is None:
                    # Plain words.
                    raise ValueError('no sync picture in the second half of the file')
                # Remember it.
                started.append(second)
                # Two entries: the same boxes, each with its own clean aperture and the new type.
                made = [(b'dvh1', owner_entry(entries[0][1], height, width)) for height in APERTURE_HEIGHTS]
                # The rebuilt sample table: pictures before `second` use entry 1, the rest entry 2.
                stbl = picture_shapes._rebuilt(stbl, made, [(0, 1), (second, 2)], offsets, sizes)
                # Put the table back into the track.
                payload = lib.encode_boxes(with_sample_table(children, stbl))
                # Done with the video track.
                done = True
            # Keep the child.
            out.append((kind, payload))
        # Without a video track there was nothing to change.
        if not done:
            # Plain words.
            raise ValueError('no video track found')
        # The new child list.
        return out

    # Rewrite the index in place.
    edit_index(path, change)
    # The picture where entry 2 starts.
    return started[0]


# Write media handler names (the track names players show) into the media 'hdlr' boxes, in the form the file uses: a text ending in a zero byte in MP4, a length byte then the text in QuickTime (component type 'mhlr'). Input: the path and a list with one name per track in file order (None leaves a track alone). Raises ValueError for a name over 255 bytes.
def set_track_names(path, names):
    # Names written so far, counted by track position.
    position = [0]

    # Build the new 'hdlr' payload for one track.
    def renamed(payload, name):
        # The text as bytes.
        text = name.encode('utf-8')
        # A QuickTime media handler has the component type 'mhlr' in bytes 4 to 8.
        if payload[4:8] == b'mhlr':
            # A length byte holds the name's size, so 255 is the longest.
            if len(text) > 255:
                # Refuse in plain words.
                raise ValueError('a QuickTime track name holds at most 255 bytes')
            # The first 24 bytes stay; then the length byte and the name.
            return payload[:24] + bytes([len(text)]) + text
        # An MP4 name is the first 24 bytes, the text and a zero byte.
        return payload[:24] + text + b'\x00'

    # The change to the movie index.
    def change(movie):
        # The result list.
        out = []
        # Each child of the index.
        for kind, payload in movie:
            # Only tracks have names.
            if kind == b'trak':
                # This track's place in file order.
                number = position[0]
                # Count it.
                position[0] += 1
                # A name was given for this track.
                if number < len(names) and names[number] is not None:
                    # Its children, with the media handler renamed.
                    children = []
                    # Each child of the track.
                    for name, body in lib.atoms(payload):
                        # Only the media box holds the handler.
                        if name == b'mdia':
                            # Its children.
                            media = [(inner, renamed(content, names[number]) if inner == b'hdlr' else content)
                                     for inner, content in lib.atoms(body)]
                            # Re-encode.
                            body = lib.encode_boxes(media)
                        # Keep the child.
                        children.append((name, body))
                    # The new track payload.
                    payload = lib.encode_boxes(children)
            # Keep the child.
            out.append((kind, payload))
        # The new child list.
        return out

    # Rewrite the index in place.
    edit_index(path, change)


# Expand the (count, value) rows of an 'stts' or 'ctts' box body into one value per sample. Input: the box body and whether values are signed (ctts version 1). Output: a list.
def expand(body, signed=False):
    # The result.
    values = []
    # Each row.
    for number in range(struct.unpack_from('>I', body, 4)[0]):
        # Count and value.
        count, value = struct.unpack_from('>Ii' if signed else '>II', body, 8 + 8 * number)
        # Repeat the value.
        values += [value] * count
    # One value per sample.
    return values


# Cut a short two-piece slice out of a real MP4 or MOV: the first `count` pictures, then `count` pictures from the first picture that uses sample description 2 (which must be a sync picture). Tracks timed like the video (the same number of samples, such as the metadata track) keep the same pieces; other tracks keep the same stretch of time from the start. The edit lists, 'cslg' and every box of the sample entries are kept byte for byte; sample groups, 'udta' and chapter data are left out. It reads only the movie index and the kept samples, so it works on a file of any size. Input: source, destination, picture count per piece. Output: destination. Raises ValueError when description 2 is missing, does not start at a sync picture, or starts too early.
def slice_sample(source, destination, count=48):
    # Read the source's movie index.
    with open(source, 'rb') as file:
        # The children of 'moov'.
        _, _, movie = lib.mp4_movie_index(file)
    # The movie timescale from the movie header (version 0: byte 12).
    movie_scale = struct.unpack_from('>I', dict(movie)[b'mvhd'], 12)[0]
    # Per track: the plan for rebuilding it. The sample data is collected as it is read.
    data, plans, pieces, video = bytearray(), [], None, None
    # Open the source once for sample reading.
    with open(source, 'rb') as file:
        # Each child of the index.
        for kind, payload in movie:
            # Only tracks are cut.
            if kind != b'trak':
                # Next child.
                continue
            # The track's children and sample table.
            children = list(lib.atoms(payload))
            # The sample table children.
            stbl = dict(picture_shapes._tables(children)[1])
            # Offsets, sizes and entry numbers of every sample.
            offsets, sizes, described, _ = picture_shapes.sample_table(list(stbl.items()))
            # The media timescale from 'mdhd'.
            mdhd = dict(lib.atoms(dict(children)[b'mdia']))[b'mdhd']
            # Version 0 or 1 positions.
            scale = struct.unpack_from('>I', mdhd, 12 if mdhd[0] == 0 else 20)[0]
            # Decode deltas, one per sample.
            deltas = expand(stbl[b'stts'])
            # The first track decides the pieces.
            if video is None:
                # Where entry 2 starts (counted from 0).
                second = next((number for number, entry in enumerate(described) if entry == 2), None)
                # Without a second description there is nothing to slice across.
                if second is None:
                    # Plain words.
                    raise ValueError('the first track has no second sample description')
                # The pieces must not overlap and must be inside the file.
                if second < count or second + count > len(sizes):
                    # Plain words.
                    raise ValueError(f'the second description starts at picture {second}: too early or too late for pieces of {count}')
                # A new description must begin at a sync picture, or the slice would not decode.
                synced = set(struct.unpack_from(f'>{struct.unpack_from(">I", stbl[b"stss"], 4)[0]}I', stbl[b'stss'], 8))
                # The picture number counts from 1 in 'stss'.
                if second + 1 not in synced:
                    # Plain words.
                    raise ValueError(f'picture {second} (the start of description 2) is not a sync picture')
                # The two pieces as (first sample, how many).
                pieces = [(0, count), (second, count)]
                # The video's sample count and timescale, used to recognise tracks timed like it.
                video = (len(sizes), scale, sum(deltas[number] for first, size in pieces for number in range(first, first + size)) / scale)
            # Samples to keep: the pieces for tracks timed like the video, else the same stretch of time from the start.
            if len(sizes) == video[0]:
                # The two pieces.
                keep = [number for first, size in pieces for number in range(first, first + size)]
            else:
                # The slice's length in this track's ticks.
                limit, keep, now = video[2] * scale, [], 0
                # Take samples from the start until the stretch is covered.
                for number, delta in enumerate(deltas):
                    # Enough taken.
                    if now >= limit:
                        # Stop.
                        break
                    # Keep this sample.
                    keep.append(number)
                    # Move on in time.
                    now += delta
            # New chunk starts, and the rows of the new sample-to-chunk table.
            chunks, rows, previous = [], [], None
            # Copy each kept sample's bytes and note where chunks begin.
            for number in keep:
                # A new chunk starts at the first sample, a new description, or a gap in sample numbers.
                if previous is None or described[number] != described[previous] or number != previous + 1:
                    # Remember where the chunk begins in the new media data.
                    chunks.append(len(data))
                    # First chunk number, samples so far (0), entry number.
                    rows.append([len(chunks), 0, described[number]])
                # One more sample in the chunk.
                rows[-1][1] += 1
                # Read it from the source.
                file.seek(offsets[number])
                # Append it to the new media data.
                data += file.read(sizes[number])
                # Remember this sample number.
                previous = number
            # Merge neighbouring rows that say the same thing.
            merged = []
            # Each row.
            for row in rows:
                # Skip a row that repeats the previous one's count and entry.
                if merged and merged[-1][1:] == row[1:]:
                    # Next row.
                    continue
                # Keep it.
                merged.append(row)
            # The new sample table, in the original order.
            new = []
            # Each table box.
            for name, body in picture_shapes._tables(children)[1]:
                # Decode times.
                if name == b'stts':
                    # Re-run-length coded for the kept samples.
                    body = run_table(runs([deltas[number] for number in keep]))
                # Composition offsets.
                elif name == b'ctts':
                    # Same version as the source.
                    version = body[0]
                    # One value per sample.
                    offsets_in = expand(body, bool(version))
                    # Re-run-length coded.
                    body = run_table(runs([offsets_in[number] for number in keep]), signed=bool(version), version=version)
                # Sync samples.
                elif name == b'stss':
                    # The source's sync sample numbers.
                    source_sync = set(struct.unpack_from(f'>{struct.unpack_from(">I", body, 4)[0]}I', body, 8))
                    # Renumbered for the slice, counted from 1.
                    kept = [place + 1 for place, number in enumerate(keep) if number + 1 in source_sync]
                    # Encoded again.
                    body = struct.pack('>II', 0, len(kept)) + struct.pack(f'>{len(kept)}I', *kept)
                # Sample dependency flags: one byte per sample after the four header bytes.
                elif name == b'sdtp':
                    # The kept bytes.
                    body = body[:4] + bytes(body[4 + number] for number in keep)
                # Sample sizes.
                elif name == b'stsz':
                    # Explicit sizes for the kept samples.
                    body = struct.pack('>III', 0, 0, len(keep)) + struct.pack(f'>{len(keep)}I', *[sizes[number] for number in keep])
                # Samples per chunk.
                elif name == b'stsc':
                    # The merged rows.
                    body = struct.pack('>II', 0, len(merged)) + b''.join(struct.pack('>III', *row) for row in merged)
                # Chunk offsets: written below, once the file layout is known.
                elif name in (b'stco', b'co64'):
                    # Mark the place with None.
                    name, body = b'co64', None
                # Sample groups name samples that may be outside the slice, so they are left out.
                elif name in (b'sgpd', b'sbgp', b'stps'):
                    # Skip the box.
                    continue
                # Keep the box.
                new.append((name, body))
            # Remember the plan: children, new table, chunk starts, timescale, length in ticks.
            plans.append((children, new, chunks, scale, sum(deltas[number] for number in keep)))
    # The file type box is copied as it is, read from the start of the source.
    with open(source, 'rb') as file:
        # Its size.
        size = struct.unpack('>I', file.read(4))[0]
        # Back to the start.
        file.seek(0)
        # The whole box.
        ftyp = file.read(size)
    # The media data uses a 64-bit size header (16 bytes) so it can be any length.
    base = len(ftyp) + 16
    # Rebuild the index: the longest track decides the movie duration.
    out, longest, plan_iter = [], 0, iter(plans)
    # Each child of the index.
    for kind, payload in movie:
        # The chapter and tag box is left out: its times would lie beyond a short slice.
        if kind == b'udta':
            # Drop it.
            continue
        # Other non-track children are kept (the movie header is fixed below).
        if kind != b'trak':
            # Keep.
            out.append((kind, payload))
            # Next child.
            continue
        # The matching plan.
        children, new, chunks, scale, length = next(plan_iter)
        # The chunk offsets as co64, now that the layout is known.
        table = struct.pack('>II', 0, len(chunks)) + struct.pack(f'>{len(chunks)}Q', *[base + start for start in chunks])
        # Fill in the placeholder.
        new = [(name, table if body is None else body) for name, body in new]
        # The track's children, with new durations; edit lists stay as they are.
        rebuilt = []
        # Each child of the track.
        for name, body in children:
            # The track header: duration in movie ticks.
            if name == b'tkhd':
                # A changeable copy.
                header = bytearray(body)
                # Duration position by version.
                at, wide = (20, 4) if header[0] == 0 else (28, 8)
                # The length in movie ticks.
                ticks = round(length * movie_scale / scale)
                # Write it.
                header[at:at + wide] = ticks.to_bytes(wide, 'big')
                # Track the longest for the movie header.
                longest = max(longest, ticks)
                # Use it.
                body = bytes(header)
            # The media box: new duration and sample table.
            elif name == b'mdia':
                # Children of the media box.
                media = []
                # Each one.
                for inner, content in lib.atoms(body):
                    # Media header: duration in media ticks.
                    if inner == b'mdhd':
                        # A changeable copy.
                        header = bytearray(content)
                        # Position by version.
                        at, wide = (16, 4) if header[0] == 0 else (24, 8)
                        # Write it.
                        header[at:at + wide] = length.to_bytes(wide, 'big')
                        # Use it.
                        content = bytes(header)
                    # Media information: swap the sample table.
                    elif inner == b'minf':
                        # Replace 'stbl'.
                        content = lib.encode_boxes([(key, lib.encode_boxes(new) if key == b'stbl' else part)
                                                    for key, part in lib.atoms(content)])
                    # Keep.
                    media.append((inner, content))
                # Re-encode.
                body = lib.encode_boxes(media)
            # Keep the child.
            rebuilt.append((name, body))
        # The new track.
        out.append((b'trak', lib.encode_boxes(rebuilt)))
    # The movie duration is the longest track (movie header version 0: bytes 16 to 20).
    out = [(kind, (payload[:16] + longest.to_bytes(4, 'big') + payload[20:]) if kind == b'mvhd' and payload[0] == 0 else payload)
           for kind, payload in out]
    # Write: file type, media data with a 64-bit size header, movie index last.
    Path(destination).write_bytes(ftyp + struct.pack('>I4sQ', 1, b'mdat', 16 + len(data)) + bytes(data) + lib.box(b'moov', lib.encode_boxes(out)))
    # Give the path back.
    return Path(destination)


# The sample file named by MEEDYA_3D_SAMPLE, or None when it is not set. Used by the real-file tests, which skip when this is None.
def sample_path():
    # The variable's value, or an empty string.
    value = os.environ.get(SAMPLE_VARIABLE, '')
    # The file must exist to be useful.
    return Path(value) if value and Path(value).is_file() else None


# Encode one run-length table of (count, value) pairs as the body of stts-like boxes. Input: list of pairs. Output: bytes.
def run_table(pairs, signed=False, version=0):
    # Header: version/flags then the row count.
    body = struct.pack('>BBBBI', version, 0, 0, 0, len(pairs))
    # Each row.
    for count, value in pairs:
        # ctts of version 1 holds signed values.
        body += struct.pack('>Ii' if signed else '>II', count, value)
    # The box payload.
    return body


# Merge a list of values into (count, value) rows.
def runs(values):
    # The rows.
    rows = []
    # Each value either extends the last row or starts a new one.
    for value in values:
        # Same as the last: count one more.
        if rows and rows[-1][1] == value:
            # Extend.
            rows[-1][0] += 1
        else:
            # New row.
            rows.append([1, value])
    # Tuples are what callers want.
    return [tuple(row) for row in rows]


# Build a tiny MP4 from track descriptions, for tests. Each track is a dict with: id, handler (b'vide', b'soun', b'meta'),
# entries (list of (type, payload) sample entries), samples (list of bytes), described (list of description numbers, default
# all 1), delta (ticks per sample), scale (media timescale), refs (list of (kind, [ids])), edit (None or (lead movie ticks,
# media_time)). Output: the bytes of an MP4 with the movie index last and 600 ticks per movie second.
def build_mp4(tracks, movie_scale=600):
    # Media data is laid out track after track.
    data = bytearray()
    # Boxes of the movie.
    traks = []
    # Each track.
    for track in tracks:
        # Samples and description numbers.
        samples = track['samples']
        # Which description each sample uses.
        described = track.get('described') or [1] * len(samples)
        # One chunk per run of equal description numbers.
        chunks, rows, at = [], [], 0
        # Walk the runs.
        while at < len(samples):
            # End of run.
            end = at
            # Extend.
            while end < len(samples) and described[end] == described[at]:
                # Next.
                end += 1
            # Offset is relative to the media data; the file offset is added below.
            chunks.append(len(data))
            # Row.
            rows.append((len(chunks), end - at, described[at]))
            # Bytes.
            data += b''.join(samples[at:end])
            # Next run.
            at = end
        # Remember what the movie writer needs.
        traks.append((track, chunks, rows))
    # File type box.
    ftyp = lib.box(b'ftyp', b'isom\x00\x00\x02\x00isomiso2mp41')
    # The media data starts after ftyp and the 8-byte media header.
    base = len(ftyp) + 8
    # Track boxes.
    boxes = []
    # Each track.
    for track, chunks, rows in traks:
        # Sample table boxes.
        scale, delta, samples = track.get('scale', 600), track.get('delta', 600), track['samples']
        # Sample descriptions.
        stsd = struct.pack('>II', 0, len(track['entries'])) + b''.join(lib.box(*entry) for entry in track['entries'])
        # Sizes, decode deltas, chunk tables.
        stbl = [(b'stsd', stsd), (b'stts', run_table([(len(samples), delta)])),
                (b'stsc', struct.pack('>II', 0, len(rows)) + b''.join(struct.pack('>III', *row) for row in rows)),
                (b'stsz', struct.pack('>III', 0, 0, len(samples)) + struct.pack(f'>{len(samples)}I', *map(len, samples))),
                (b'co64', struct.pack('>II', 0, len(chunks)) + struct.pack(f'>{len(chunks)}Q', *[base + c for c in chunks]))]
        # Media duration in media ticks.
        length = delta * len(samples)
        # Header boxes: version 0.
        mdhd = struct.pack('>IIIIIHH', 0, 0, 0, scale, length, 0x55c4, 0)
        # Handler box: version/flags, predefined, type, 3 reserved, empty name.
        hdlr = struct.pack('>II4s12sB', 0, 0, track['handler'], b'\x00' * 12, 0)
        # Media information: a minimal header by kind plus the table.
        minf = lib.encode_boxes([(b'vmhd', b'\x00\x00\x00\x01' + b'\x00' * 8)] if track['handler'] == b'vide' else []) \
            + lib.box(b'stbl', lib.encode_boxes(stbl))
        # Track header: version 0, enabled, ID, duration in movie ticks, identity matrix.
        movie_length = round(length * movie_scale / scale)
        # Fixed part of the header.
        tkhd = (struct.pack('>IIIII', 0x00000003, 0, 0, track['id'], 0) + struct.pack('>I', movie_length)
                + b'\x00' * 8 + struct.pack('>hhhh', 0, 0, 0, 0)
                + struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000) + struct.pack('>II', 0, 0))
        # Children of the track in the usual order.
        children = [(b'tkhd', tkhd)]
        # Optional edit list: (lead in movie ticks, first media tick played).
        if track.get('edit'):
            # Lead and skip.
            lead, skip = track['edit']
            # Rows.
            rows_e = ([(lead, -1, 0x10000)] if lead else []) + [(movie_length, skip, 0x10000)]
            # Edit list box.
            children.append((b'edts', lib.box(b'elst', struct.pack('>II', 0, len(rows_e))
                                              + b''.join(struct.pack('>IiI', *r) for r in rows_e))))
        # Track references.
        if track.get('refs'):
            # One box per kind.
            children.append((b'tref', lib.encode_boxes([(kind, b''.join(struct.pack('>I', i) for i in ids))
                                                        for kind, ids in track['refs']])))
        # Media box.
        children.append((b'mdia', lib.encode_boxes([(b'mdhd', mdhd), (b'hdlr', hdlr), (b'minf', minf)])))
        # Finished track.
        boxes.append((b'trak', lib.encode_boxes(children)))
    # Movie header: version 0, 600 ticks per second, duration, rate 1, volume 1, identity matrix, next track ID.
    longest = max(round(t.get('delta', 600) * len(t['samples']) * movie_scale / t.get('scale', 600)) for t in tracks)
    # The header bytes.
    mvhd = (struct.pack('>IIIII', 0, 0, 0, movie_scale, longest) + struct.pack('>IHH', 0x10000, 0x100, 0) + b'\x00' * 8
            + struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000) + b'\x00' * 24
            + struct.pack('>I', max(t['id'] for t in tracks) + 1))
    # The whole file: ftyp, media data, movie index.
    return ftyp + lib.box(b'mdat', bytes(data)) + lib.box(b'moov', lib.encode_boxes([(b'mvhd', mvhd)] + boxes))
