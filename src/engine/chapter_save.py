# Save changed chapters into a staged copy of a file, check it, and hand it to the worker to replace the original.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Packages C3 to C5 of docs/plans/chapter-editor-and-release-items.md, section 6.4 (D-119, D-120, D-121).

Nothing here ever opens the original for writing. Every format works the same way:

1. `staged_copy` makes a copy in the staging folder, beside the file: an instant clone on APFS, else a full copy after
   a check that the volume has room (file size x 1.02 + 256 MB). If there is no room the save is refused with the
   amounts; it never falls back to editing in place.
2. A format function changes the copy only (MKV: `mkvpropedit`; MP4 and MOV: the index; sound files: FFmpeg).
3. The copy is checked against the original: the new chapters equal the intended ones, and everything else is unchanged.
4. The caller (`remux_helper.save_chapters`) replaces the original with the verified copy through the same route as
   Metadata Save Changes (`trash_original_and_publish`), after the revision of the original has been checked again.
"""
# Free space, including what macOS can clear (D-633).
import free_space
# How it fits: remux_helper.save_chapters (the worker) calls stage() for a changed chapter list. This module builds a
# verified staged copy and never touches the original; the caller publishes it. Per-format writers: stage_matroska
# (MKV and WebM, through mkvpropedit), stage_quicktime (MP4, M4A, MOV, through chapter_mp4.py) and stage_sound (MP3,
# FLAC, Ogg, through chapter_sound.py or FFmpeg). apply_to_output() does the same for a finished remux output.
# Standard-library modules used: hashlib (SHA-256 digests), json, os, pathlib, re (regular expressions), shutil (free
# disk space and file copy), struct (only its error type here) and subprocess (runs the external tools).
import hashlib
# json parses and writes JSON text (https://docs.python.org/3/library/json.html).
import json
# os gives file and folder operations (https://docs.python.org/3/library/os.html).
import os
# Path builds file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# re runs regular expressions (https://docs.python.org/3/library/re.html).
import re
# shutil checks free disk space and copies files (https://docs.python.org/3/library/shutil.html).
import shutil
# struct is imported only for its error type, raised when binary data is damaged (https://docs.python.org/3/library/struct.html).
import struct
# subprocess runs the external tools (https://docs.python.org/3/library/subprocess.html).
import subprocess

# Project modules: chapter_files reads and probes files, chapter_mp4 writes MP4 chapters, chapter_pictures handles chapter
# pictures, web_optimised moves the index to the front, chapter_sound writes MP3 and FLAC tags, chapters is the document
# model and its rules, job_control manages staging folders, mp4_edits and library_metadata are the box helpers, safe_xml
# parses XML without unsafe features.
import chapter_files
# chapter_mp4 writes chapters into MP4, M4A and MOV files.
import chapter_mp4
# chapter_pictures reads and writes the pictures attached to chapters.
import chapter_pictures
# web_optimised moves the index (moov box) to the front of an MP4 so it can start playing before it is fully downloaded.
import web_optimised
# chapter_sound writes chapters into MP3 and FLAC tags.
import chapter_sound
# chapters is the chapter document model and its rules.
import chapters
# job_control manages the staging folders.
import job_control
# mp4_edits is one of the MP4 box helpers.
import mp4_edits
# library_metadata supplies the MP4 box readers; imported under the short name `library`.
import library_metadata as library
# safe_xml parses XML without unsafe features such as external entities.
import safe_xml

# Spare room, as a fraction of the file size, that a full copy needs on top of the size itself (2 percent).
EXTRA_FRACTION = 0.02
# Fixed extra room: 256 MiB (256 * 1024 * 1024 bytes).
EXTRA_BYTES = 256 * 1024 * 1024
# Matroska XML element names whose order matters when two chapter documents are compared (see _canonical).
ORDERED_TAGS = ('EditionEntry', 'ChapterAtom', 'ChapterDisplay', 'EditionDisplay')


# Input: a size in bytes. Output: text such as '1.5 GB' (decimal gigabytes, one decimal place) for messages.
def gigabytes(size):
    # f-string with a format spec: .1f means one digit after the decimal point.
    return f'{size / 1e9:.1f} GB'


# Input: a file size in bytes. Output: the free space a full copy needs: size plus EXTRA_FRACTION plus EXTRA_BYTES
# (the same rule as chapter_mp4.write_chapters' rewrite check).
def needed_space(size):
    # Whole bytes: size times 1.02, plus the fixed extra.
    return int(size * (1 + EXTRA_FRACTION)) + EXTRA_BYTES


# Alias so callers can use chapter_save.revision; it identifies the version of a file (used to detect a changed original).
revision = chapter_files.revision


# Input: source and target paths. Output: True if an APFS clone (copy-on-write, no extra space) was made, else False.
# Side effects: creates target; a failed attempt removes the partial target. Runs /bin/cp with -c (clone) and -p (keep
# times and permissions).
def clone(source, target):
    """An APFS clone (no extra space), or False when the volume cannot make one."""
    # Run cp without a shell; capture_output=True keeps its messages instead of printing them.
    result = subprocess.run(['/bin/cp', '-c', '-p', str(source), str(target)], capture_output=True)
    # A nonzero exit status means the volume cannot clone (for example not APFS).
    if result.returncode:
        # Remove any partial file; missing_ok avoids an error if none exists.
        Path(target).unlink(missing_ok=True)
        # Tell the caller to fall back to a full copy.
        return False
    # Cloned.
    return True


# Input: source path, staging folder, optional free_bytes (test hook) and say (progress callback). Output: the path of
# the copy. Refuses with ValueError before writing when a full copy would not fit, and on FAT32 when the file is over
# 4 GB. Never falls back to editing the original in place.
def staged_copy(source, folder, free_bytes=None, say=None):
    """A copy of source named like it inside folder. Refuses, before writing anything, when a full copy would not
    fit. Returns the staged path."""
    # Both as Path objects; the copy keeps the original's file name inside the staging folder.
    source, target = Path(source), Path(folder) / Path(source).name
    # Try the free instant clone first.
    if clone(source, target):
        # Done; no room check needed.
        return target
    # The original's size in bytes.
    size = source.stat().st_size
    # Room a real copy needs.
    needed = needed_space(size)
    # Free bytes on the staging volume (or the value the test passed).
    fits, found = free_space.check(folder, needed, free_bytes)
    # Not enough room.
    if not fits:
        # Refuse; the message gives both amounts in GB.
        raise ValueError(f'There is not enough room to edit this file safely: it needs {gigabytes(needed)} free on '
                         f'this drive and {free_space.said(found)}. Nothing was changed.')
    # Tell the person a slow full copy is starting.
    if say:
        # Progress message.
        say('Making a full copy to edit (this drive cannot clone files)…')
    # Copy, and clean up if it fails.
    try:
        # Copy the bytes only; attributes are copied afterwards.
        shutil.copyfile(source, target)
    # The copy failed part-way.
    except OSError as error:
        # Remove the partial copy.
        target.unlink(missing_ok=True)
        # errno 27 (EFBIG, file too large) is what a FAT32 volume reports for a file over 4 GB.
        if error.errno == 27:
            # Say why in plain words.
            raise ValueError('This drive cannot hold a file over 4 GB (it is formatted as FAT32), so a copy to edit '
                             'cannot be made. Nothing was changed.') from None
        # Any other OS error is passed on unchanged.
        raise
    # Copy the modification time, permissions and similar attributes to the new copy.
    library.copy_file_attributes(source, target)
    # The finished copy.
    return target


# Input: the command and its arguments (anything convertible to text), and the exit codes that count as success.
# Output: the finished process. Raises ValueError, with the tail of the tool's own output, on any other exit code.
def run_tool(arguments, allowed=(0,)):
    # Run it without a shell; capture stdout and stderr as bytes.
    result = subprocess.run(list(map(str, arguments)), capture_output=True)
    # An unexpected exit status.
    if result.returncode not in allowed:
        # Decode the tool's output, replacing bytes that are not valid UTF-8, and trim.
        message = (result.stdout + result.stderr).decode(errors='replace').strip()
        # Name the tool (its file name) and show the last 400 characters of its message.
        raise ValueError(f'{Path(str(arguments[0])).name} could not do this: {message[-400:]}')
    # The process result for the caller to read.
    return result


# Input: a media file path and the tools dictionary. Output: a hex SHA-256 over FFmpeg's 'framemd5' lines (each packet's
# time, size and checksum) for every video, audio and subtitle stream, so two files with identical media give the same
# value even if their containers differ. Raises ValueError if FFmpeg fails. See the docstring for the chapter picture
# track exclusion. Side effects: runs ffprobe and ffmpeg.
def packet_digest(path, tools, keep_times=False):
    """One digest of every packet (its time, size and bytes) of every picture, sound and subtitle track, in one pass.
    The hidden picture track of chapter pictures (FFmpeg lists it as a picture stream marked timed_thumbnails) is not
    part of the film: it is checked on its own by `verify_pictures`."""
    # Ask ffprobe (the media inspector) for each stream's index and whether it is flagged timed_thumbnails.
    probe = subprocess.run([tools['ffprobe'], '-v', 'error', '-show_entries', 'stream=index,codec_name,codec_type:stream_disposition=timed_thumbnails',
                            '-of', 'json', str(path)], capture_output=True)
    # Stream numbers to leave out.
    skip = []
    # Uncompressed (PCM) sound streams of an MP4 or MOV: compared as one hash of all their bytes (D-601).
    whole = []
    # The streams as listed (None when they could not be read).
    streams = None
    # The JSON may be malformed.
    try:
        # D-610: a failed ffprobe is not an answer, whatever it printed: the list is then treated as unreadable.
        if probe.returncode != 0:
            # Handled as unreadable below.
            raise ValueError('ffprobe failed')
        # The streams as listed.
        streams = json.loads(probe.stdout or b'{}').get('streams', [])
        # Collect streams flagged as timed thumbnails (the hidden chapter picture track).
        skip = [item['index'] for item in streams if (item.get('disposition') or {}).get('timed_thumbnails')]
        # D-601: the web-optimised re-order may group PCM sound into other chunks, and FFmpeg cuts PCM packets by chunk, so
        # the packets differ in number while every byte and every sound is the same. Only for MP4 and MOV (keep_times).
        if keep_times:
            # Stream numbers of PCM sound.
            whole = [item['index'] for item in streams if str(item.get('codec_name', '')).startswith('pcm_')
                     and item['index'] not in skip]
    # Bad JSON or unexpected shape.
    except (ValueError, KeyError, TypeError):
        # Then nothing is skipped and no stream is hashed whole.
        skip, whole, streams = [], [], None
    # PCM streams are left out of the packet lines and hashed whole below.
    skip = skip + whole
    # Whether anything is left to list packets for (D-608): a picture, non-PCM sound or subtitle stream. With none left FFmpeg has
    # nothing to write and fails ("Output file does not contain any stream"), as it did for a file whose only stream is PCM sound.
    # D-610: when the stream list could not be read, or ffprobe failed, or it listed nothing for a real file, FFmpeg is run (it then
    # refuses honestly if it cannot read the file either): an empty list must never mean "nothing to check".
    run = not streams or any(item.get('codec_type') in ('video', 'audio', 'subtitle') and item['index'] not in skip
                                 for item in streams)
    # The running hash.
    digest = hashlib.sha256()
    # Only when there is something to list.
    if run:
        # Select all video, audio and subtitle streams ('?' means "if any"), then remove each skipped stream with a negative map
        # ('-0:N').
        maps = ['-map', '0:v?', '-map', '0:a?', '-map', '0:s?'] + [part for index in skip for part in ('-map', f'-0:{index}')]
        # Start ffmpeg in copy mode writing framemd5 lines to standard output ('-' means stdout); '-nostdin' stops it reading the
        # keyboard and the error stream is discarded. With keep_times (MP4 and MOV) '-copyts' keeps the times as stored: without it FFmpeg
        # shifts every time by the whole file's start, and a copy that gains a hidden picture track starting at 0 would shift the film's
        # times although the film's own packets are identical (a B-frame MP4 with no edit list was wrongly refused for this). The other
        # routes rewrite the file with FFmpeg, which moves a late start to 0, so they must compare without it.
        process = subprocess.Popen([tools['ffmpeg'], '-v', 'error', '-nostdin', *(['-copyts'] if keep_times else []), '-i', str(path), *maps, '-c', 'copy',
                                    '-f', 'framemd5', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # Read the lines as they arrive, closing the pipe afterwards.
        with process.stdout:
            # One packet per line.
            for line in process.stdout:
                # Lines starting with '#' are header comments that differ between files (file name, stream list), so they are skipped.
                if not line.startswith(b'#'):
                    # Feed the packet line into the hash.
                    digest.update(line)
        # Wait for ffmpeg to finish; a nonzero exit status means it failed.
        if process.wait():
            # Refuse: the check could not be done.
            raise ValueError('The packets of the file could not be read to check the copy.')
    # Each PCM stream: one hash of all its bytes, whatever the packet boundaries (D-601).
    for index in whole:
        # Copy the stream's bytes to FFmpeg's hash muxer.
        done = subprocess.run([tools['ffmpeg'], '-v', 'error', '-nostdin', '-ignore_editlist', '1', '-i', str(path), '-map', f'0:{index}', '-c', 'copy',
                               '-f', 'hash', '-hash', 'sha256', '-'], capture_output=True)
        # A failure means the check could not be done.
        if done.returncode:
            # Refuse.
            raise ValueError('The packets of the file could not be read to check the copy.')
        # Feed the stream number and its hash into the digest.
        digest.update(f'pcm {index} '.encode() + done.stdout)
    # The hash as hexadecimal text.
    return digest.hexdigest()


# What a WebM file cannot hold (measured with mkvpropedit 103.0: it writes none of these, and leaves out an English
# language element because English is the default): both sides are compared without them.
# The chapter elements a WebM file cannot hold; they are removed from both sides before comparing (measured, see the
# comment above).
WEBM_DROPPED = {'EditionUID', 'EditionFlagDefault', 'EditionFlagHidden', 'EditionFlagOrdered', 'ChapterFlagHidden',
                'ChapterFlagEnabled', 'ChapLanguageIETF', 'EditionDisplay', 'ChapterCountry'}   # country: mkvpropedit adds it (measured with 104.0)


# Input: an XML element of a Matroska chapter document and whether the file is WebM. Output: a nested tuple (tag, text,
# sorted other children, ordered children) that two equivalent documents share, so the written chapters can be compared
# with the intended ones. Reasons are in the comment inside; RFC 9559 is the Matroska specification.
def _canonical(element, webm=False):
    # RFC 9559: where a BCP 47 element is present the legacy language and country elements MUST be ignored, and
    # MKVToolNix works them out itself (it adds ChapterCountry and picks its own three-letter code), so they are
    # not compared. The BCP 47 text is compared in the case convention, as MKVToolNix stores it.
    # True when the element has a BCP 47 language element (and the file is not WebM): then the older language elements are
    # ignored.
    has_tag = not webm and any(child.tag in ('ChapLanguageIETF', 'EditionLanguageIETF') for child in element)

    # Local helper: True when a child should take part in the comparison.
    def kept(child):
        # A BCP 47 tag of 'und' (undetermined) says nothing, so it is ignored.
        if child.tag == 'ChapLanguageIETF' and (child.text or '').strip() == 'und':
            # Leave it out.
            return False
        # With a BCP 47 element present, the legacy language and country elements are ignored.
        if has_tag and child.tag in ('ChapterLanguage', 'ChapterCountry'):
            # Leave it out.
            return False
        # For WebM, ignore the elements it cannot hold and an English language element (English is the default).
        if webm and (child.tag in WEBM_DROPPED or (child.tag == 'ChapterLanguage' and (child.text or '').strip() == 'eng')):
            # Leave it out.
            return False
        # Compare this child.
        return True
    # Children whose order does not matter: canonicalise each and sort so order differences vanish.
    others = sorted(_canonical(child, webm) for child in element if child.tag not in ORDERED_TAGS and kept(child))
    # Children whose order matters (editions, chapter atoms, displays): keep their order.
    ordered = [_canonical(child, webm) for child in element if child.tag in ORDERED_TAGS and kept(child)]
    # The element's own text with surrounding spaces removed.
    text = (element.text or '').strip()
    # Language tags are compared in the case convention MKVToolNix stores.
    if element.tag in ('ChapLanguageIETF', 'EditionLanguageIETF'):
        # Normalise the case, for example 'zh-hant' to 'zh-Hant'.
        text = chapters.case_tag(text)
    # The comparable form.
    return (element.tag, text, tuple(others), tuple(ordered))


# ---------------------------------------------------------------- MKV and WebM (package C3)

# Input: a Matroska path and the tools. Output: the 'mkvmerge -J' JSON as a dictionary (tracks, attachments, tags) without
# the file name and the chapters, which a chapter edit is meant to change. Used to prove nothing else changed.
def identification(path, tools):
    """The track, attachment and tag lists of a Matroska file, without what a chapter edit is meant to change."""
    # Run mkvmerge in JSON mode and parse its output.
    data = json.loads(run_tool([tools['mkvmerge'], '-J', path]).stdout)
    # Remove the file name, which differs between the original and the copy.
    data.pop('file_name', None)
    # Remove the chapters, which are meant to change.
    data.pop('chapters', None)
    # The remaining facts.
    return data


# The tags that hold a link to another file's segment (the specification calls it ChapterSegmentUUID and mkvextract
# writes ChapterSegmentUID; both spellings are accepted).
SEGMENT_TAGS = ('ChapterSegmentUID', 'ChapterSegmentUUID', 'ChapterSegmentEditionUID')


# The trimmed text of a child element. Inputs: an XML element and a child tag name. Output: the text, or None when the child is missing.
# An empty child gives an empty string.
def _text_of(element, tag):
    # The trimmed text of the first child with this tag, or None when the child is missing.
    child = element.find(tag)
    # `(child.text or '')` turns a missing text into an empty string before strip() removes spaces.
    return None if child is None else (child.text or '').strip()


# Reads a yes/no child as 0 or 1. Inputs: an element and a tag. Output: 1 unless the child is missing, empty or '0'.
def _flag_of(element, tag):
    # A yes/no child as 0 or 1. A missing flag counts as 0, so a file that leaves a flag out and one that writes 0 agree.
    return 1 if _text_of(element, tag) not in (None, '', '0') else 0


# Reads a chapter time. Inputs: an element and a tag. Output: whole nanoseconds, or None when the chapter has no such time.
def _time_of(element, tag):
    # A chapter time in whole nanoseconds, or None when the chapter has no such time. Both sides use the same parser,
    # so 00:00:41.174000000 and 0:41.174 are equal and one nanosecond of difference is not.
    text = _text_of(element, tag)
    # Parse the text with the shared chapter time parser.
    return None if not text else chapters.parse_time(text)


# The titles of an edition or chapter. Inputs: an element, the wrapper tag (for example ChapterDisplay) and the title tag.
# Output: a list of texts in stored order (missing titles become '').
def _titles_of(element, wrapper, tag):
    # The titles of an edition or chapter in stored order (text only; languages are compared by `_canonical`).
    return [(_text_of(display, tag) or '') for display in element.findall(wrapper)]


# Compares the chapters of one level of the wanted and written XML, in order, and then each level below.
# Inputs: the wanted element, the written element, a label used in messages and `webm` (True when the file cannot hold the hidden and enabled flags).
# Output: a list of plain sentences, one per difference; empty when equal.
def _chapter_problems(wanted, found, where, webm):
    # Walk the chapters of one level in order; return the plain-English differences found (empty when equal).
    problems = []
    # The chapter elements of each side.
    wanted_atoms, found_atoms = wanted.findall('ChapterAtom'), found.findall('ChapterAtom')
    # A different count means a chapter was lost or added; stop here because pairing would be meaningless.
    if len(wanted_atoms) != len(found_atoms):
        # Return the one sentence for this level.
        return [f'{where} holds {len(found_atoms)} chapters in the copy but {len(wanted_atoms)} were asked for']
    # Walk the pairs, counting chapters from 1 for the messages.
    for number, (want, got) in enumerate(zip(wanted_atoms, found_atoms), 1):
        # Label used in the messages for this chapter.
        here = f'{where}, chapter {number}'
        # The ID is compared only when the intended chapter states one (fill_uids gives every editable chapter one).
        if _text_of(want, 'ChapterUID') and _text_of(want, 'ChapterUID') != _text_of(got, 'ChapterUID'):
            # The IDs differ.
            problems.append(f'{here} has a different ID')
        # The start and the end, exactly, in nanoseconds.
        for tag, word in (('ChapterTimeStart', 'start'), ('ChapterTimeEnd', 'end')):
            # Compare the times as exact whole nanoseconds.
            if _time_of(want, tag) != _time_of(got, tag):
                # Name which time differs.
                problems.append(f'{here} has a different {word} time')
        # Hidden and enabled flags (enabled is 1 unless written as 0); WebM cannot hold either.
        if not webm:
            # Hidden flag compare.
            if _flag_of(want, 'ChapterFlagHidden') != _flag_of(got, 'ChapterFlagHidden'):
                # The hidden settings differ.
                problems.append(f'{here} has a different hidden setting')
            # Enabled is true unless written as 0 on either side; compare those truth values.
            if (_text_of(want, 'ChapterFlagEnabled') == '0') != (_text_of(got, 'ChapterFlagEnabled') == '0'):
                # The enabled settings differ.
                problems.append(f'{here} has a different enabled setting')
        # The names, in stored order.
        if _titles_of(want, 'ChapterDisplay', 'ChapterString') != _titles_of(got, 'ChapterDisplay', 'ChapterString'):
            # The names differ.
            problems.append(f'{here} has different names')
        # The link to another file's segment and edition.
        if any((_text_of(want, tag) or '').lower() != (_text_of(got, tag) or '').lower() for tag in SEGMENT_TAGS):
            # The links differ (compared in lower case).
            problems.append(f'{here} links to a different file or edition')
        # Nested chapters: the same walk, one level down.
        problems += _chapter_problems(want, got, here, webm)
    # Every difference found at this level and below.
    return problems


def verify_editions(intended, written, webm=False):
    """Compare the editions that were meant to be written (`intended`, a root XML element) with the ones read back from
    the copy (`written`). Checks edition by edition: how many there are, their order, their IDs, the ordered, default
    and hidden flags, their titles, and every chapter (ID, start and end exactly in nanoseconds, names, flags, linked
    file and edition). Raises ValueError in plain words naming the first three differences. It runs on a staged copy,
    so a failure publishes nothing and the original is untouched (D-119, D-240, #392 WP-5). A WebM file cannot hold the
    ordered, default or hidden flags or the IDs (WEBM_DROPPED), so those are not compared for it."""
    # The edition (chapter set) elements of each side.
    wanted, found = intended.findall('EditionEntry'), written.findall('EditionEntry')
    # A different count of sets means one was lost or added.
    if len(wanted) != len(found):
        # Refuse with a plain sentence for the person.
        raise ValueError(f'The copy holds {len(found)} chapter sets but {len(wanted)} were asked for. Nothing was changed.')
    # Differences found.
    problems = []
    # Walk the pairs of sets, counting from 1.
    for number, (want, got) in enumerate(zip(wanted, found), 1):
        # Label for the messages.
        where = f'Chapter set {number}'
        # The set's place in the list is its order, so a wrong ID at a place also shows a changed order.
        if not webm and _text_of(want, 'EditionUID') and _text_of(want, 'EditionUID') != _text_of(got, 'EditionUID'):
            # Report the ID or order problem.
            problems.append(f'{where} has a different ID, or the sets are in a different order')
        # WebM cannot hold these flags or IDs, so they are not compared for it.
        if not webm:
            # The three flags of a set.
            for tag, word in (('EditionFlagOrdered', 'ordered'), ('EditionFlagDefault', 'default'),
                              ('EditionFlagHidden', 'hidden')):
                # Compare the flag as 0 or 1.
                if _flag_of(want, tag) != _flag_of(got, tag):
                    # Name which flag differs.
                    problems.append(f'{where} has a different {word} setting')
            # Compare the set titles.
            if _titles_of(want, 'EditionDisplay', 'EditionString') != _titles_of(got, 'EditionDisplay', 'EditionString'):
                # Report the title difference.
                problems.append(f'{where} has a different title')
        # Then compare the chapters inside the set.
        problems += _chapter_problems(want, got, where, webm)
    # Any difference is a refusal.
    if problems:
        # Show at most three differences, with a count of the rest.
        shown = '; '.join(problems[:3]) + (f' (and {len(problems) - 3} more)' if len(problems) > 3 else '')
        # Refuse: the staged copy is not published.
        raise ValueError('The chapters written into the copy are not the chapters that were asked for: ' + shown +
                         '. Nothing was changed.')


# Input: the original path, the staged copy, the chapter document, the tools, a progress callback and whether the file is
# WebM. Output: the staged path. Writes the chapters with mkvpropedit, reads them back with mkvextract, and checks the
# chapters, the track/tag/attachment list and every packet. Raises ValueError, with "Nothing was changed.", on any
# difference. Side effects: changes only the staged copy; writes chapters.xml next to it.
def stage_matroska(source, staged, document, tools, say=None, webm=False):
    """Write `document` as the chapters of the staged copy with mkvpropedit and check it. Raises ValueError."""
    # Do-nothing callback if none was given.
    say = say or (lambda text: None)
    # Give every edition and chapter a unique id Matroska needs.
    chapters.fill_uids(document)
    # The chapters as the XML the check will compare against.
    intended = chapters.to_matroska_xml(document)
    # Record the other facts of the copy before changing it.
    before = identification(staged, tools)
    # There are chapters to write.
    if document['editions']:
        # The XML file goes in the staging folder, beside the copy.
        xml = Path(staged).parent / 'chapters.xml'
        # Write it as UTF-8.
        xml.write_text(chapters.export_xml(document), encoding='utf-8')
        # The file name mkvpropedit will read.
        argument = str(xml)
    # No chapters: an empty argument removes them all.
    else:
        # Empty file name means "remove chapters".
        argument = ''
    # Progress message.
    say('Writing the chapters into the copy…')
    # Run mkvpropedit; exit code 1 is a warning (it still worked), 2 is an error and raises.
    result = run_tool([tools['mkvpropedit'], staged, '--chapters', argument], allowed=(0, 1))
    # Warnings are passed on to the person.
    if result.returncode == 1:
        # Show the last 300 characters.
        say('MKVToolNix said: ' + result.stdout.decode(errors='replace').strip()[-300:])
    # Progress message.
    say('Checking the chapters in the copy…')
    # Read the chapters back from the copy as XML, dropping a UTF-8 byte order mark (EF BB BF) if there is one.
    written = run_tool([tools['mkvextract'], staged, 'chapters', '-']).stdout.removeprefix(b'\xef\xbb\xbf').strip()
    # Chapters were meant to be written.
    if document['editions']:
        # They must exist and match the intended ones after normalising (see _canonical).
        # WP-5 (#392): sets, order, IDs, flags, titles and every time are checked on their own first so the message
        # says what differs; the whole-tree check below still runs after it.
        if written:
            # Compare set by set first, so the message says what differs.
            verify_editions(intended, safe_xml.fromstring(written), webm)
        # A full comparison of the whole tree follows; the written text must also match exactly after normalising.
        if not written or _canonical(safe_xml.fromstring(written), webm) != _canonical(intended, webm):
            # Refuse.
            raise ValueError('The chapters written into the copy are not the chapters that were asked for. '
                             'Nothing was changed.')
    # No chapters were meant to be written but some remain.
    elif written:
        # Refuse.
        raise ValueError('The chapters could not be removed from the copy. Nothing was changed.')
    # Nothing but the chapters may have changed in the track, tag and attachment list.
    if identification(staged, tools) != before:
        # Refuse.
        raise ValueError('The tracks, tags or attachments of the copy changed. Nothing was changed.')
    # Progress message.
    say('Checking every packet of the copy against the original…')
    # Compare all media packets of the copy and the original.
    if packet_digest(staged, tools) != packet_digest(source, tools):
        # Refuse.
        raise ValueError('The pictures or sound of the copy differ from the original. Nothing was changed.')
    # The verified copy.
    return staged


# Input: the job dictionary ('source', 'document' and optional picture and tag-loss settings) and the tools. Output:
# (the resolved document, file facts, file family). Raises ValueError when a chapter picture is missing or the checks
# find a blocking error. Side effects: changes the document (picture folder, automatic-picture flag, agreed tag loss,
# resolved times, ids).
def prepare(job, tools):
    """The document, resolved to nanoseconds and checked, with the file's facts. Refuses when the checks find an error.

    Returns (document, info, kind). job: {'source', 'document'}.
    """
    # The original file.
    source = Path(job['source'])
    # The file family ('mkv', 'mp4', 'mp3', ...).
    kind = chapter_files.family(source)
    # Duration, frame time and whether it has video, from ffprobe.
    info = chapter_files.probe_summary(source, tools)
    # The chapter document from the editor.
    document = job['document']
    # Reject a document whose structure is wrong.
    chapter_files.validate_shape(document)
    # Where the chapter pictures are stored; empty when none.
    document['pictureFolder'] = job.get('pictureFolder') or ''
    # True only when the job says exactly true (not merely truthy).
    document['automaticPictures'] = job.get('automaticPictures') is True
    # Details of an MP3 tag the person agreed to lose.
    agreed = job.get('agreedTagLoss', [])   # what the person agreed to lose from an MP3 tag; none when not sent
    # Keep only a list, as text items; anything else becomes empty.
    document['agreedTagLoss'] = [str(item) for item in agreed] if isinstance(agreed, list) else []
    # Every chapter that names a picture file.
    for _, chapter in chapter_pictures.pictured(document):
        # Read and check the picture now so a missing or changed file stops the save before any work.
        chapter_pictures.load(document['pictureFolder'], chapter['picture'])   # missing or changed: stop before any work
    # MP4-family files keep pictures in one format.
    if kind in chapters.MP4_FAMILY:
        # A JPEG the person chose beside the PNG pictures the file keeps is made PNG; the check predicts the same.
        # Convert a JPEG chosen beside PNG pictures the file keeps, so the check and the save agree.
        chapter_pictures.unify_formats(document, tools)
    # A function turning frame-based times into time, from the file's frame rate.
    frames, _ = chapter_files._resolver(source, tools, info)
    # Convert every chapter start to nanoseconds.
    chapters.resolve_times(document, frames)
    # Give new chapters and sets ids.
    chapters.fill_uids(document)  # a chapter or set made in the editor has none yet
    # The problems that stop a save (warnings are not included).
    errors = chapters.blocking(chapters.check(document, kind, info['duration'], info['frameNs']))
    # With automatic pictures on for a video file that can supply them, the "mixed pictures" error is expected to be fixed by
    # the save, so it is not blocking now. The backslash continues the condition.
    if document['automaticPictures'] and info.get('hasVideo') and kind in chapters.MP4_FAMILY and kind != 'm4a' \
            and not chapter_pictures.automatic_unavailable(source, tools, info):
        # Drop that one error code.
        errors = [error for error in errors if error['code'] != 'mixed-pictures']   # the save adds the missing ones
    # Something blocks the save.
    if errors:
        # Mention how many other problems there are.
        more = f' (and {len(errors) - 1} more)' if len(errors) > 1 else ''
        # Refuse with the first problem.
        raise ValueError(f'The chapters have a problem that must be fixed before saving: {errors[0]["message"]}{more}')
    # The three results.
    return document, info, kind


# ---------------------------------------------------------------- MP4, M4A, M4V and MOV (package C4)

# Length of one chapter track tick in nanoseconds (1e9 / 90,000); the allowed rounding difference when verifying times.
TICK_NS = chapters.NS / chapter_mp4.TICKS


# Input: the document and file family. Output: (rows, languages): rows are (start ns, end ns, {tag: name}) of the first
# set's top level, with hidden and disabled chapters left out, and languages with the main one first. The first chapter
# starts at 0 (D-090) and names are kept for every language the format holds (D-121).
def intended_rows(document, kind):
    """(rows, languages) the file will hold: the first set's top level, hidden and disabled chapters left out, the
    first chapter at 0 (D-090), names in every language the format keeps (D-121)."""
    # Flatten the document to the rows the format can hold.
    rows, languages = chapters.plain_list(document, kind)
    # The first chapter must start at time zero.
    if rows and rows[0][0] > 0:
        # Replace the first row with one starting at 0 (tuples cannot change).
        rows[0] = (0, rows[0][1], rows[0][2])
    # Both results.
    return rows, languages


# Input: the document. Output: a list with, for each chapter that becomes a row, its picture bytes or None. Reads the
# picture files from the picture folder (checked by chapter_pictures.load).
def picture_bytes(document):
    """One JPEG (bytes) or None for each chapter `plain_list` turns into a row, from the picture folder, checked."""
    # The folder, or empty.
    folder = document.get('pictureFolder') or ''
    # One entry per chapter: the picture's bytes, or None if the chapter has no picture.
    return [chapter_pictures.load(folder, chapter['picture']) if chapter.get('picture') else None
            for chapter in chapters.plain_chapters(document)]


# Start of the message used when automatic pictures could not be made.
AUTOMATIC_SKIPPED = 'No automatic chapter pictures were added, because a frame could not be taken exactly:'


# Input: source path, document, file family, tools and a message callback. Output: the number of pictures added. With the
# setting on, a video file with chapters that have no picture gets the frame at each such chapter's start (D-126).
# Raises ValueError when some chapters would have pictures and others could not (a file keeps pictures for all chapters or none).
def add_automatic_pictures(source, document, kind, tools, say):
    """With the setting on, give each chapter of a video file that has no picture the frame at its start (D-126)."""
    # Only for MP4-family video files with the setting on (M4A has no video).
    if not document.get('automaticPictures') or kind not in chapters.MP4_FAMILY or kind == 'm4a':
        # Nothing added.
        return 0
    # Look at the source again.
    info = chapter_files.probe_summary(source, tools)
    # No video, so no frames to take.
    if not info.get('hasVideo'):
        # Nothing added.
        return 0
    # A reason why exact frames cannot be taken, or empty.
    cannot = chapter_pictures.automatic_unavailable(source, tools, info)
    # Frames are unavailable for this file.
    if cannot:
        # Only say so when some chapter lacks a picture.
        if any(not chapter.get('picture') for chapter in chapters.plain_chapters(document)):
            # Tell the person (they were told before they agreed, too).
            say(cannot)   # the check told the person this before they agreed; the chapters are saved without them
        # Nothing added.
        return 0
    # Progress message.
    say('Taking the first frame of each chapter that has no picture…')
    # Take the frames; returns the number added and a list of failure messages.
    added, failed = chapter_pictures.automatic_first_frames(document, source, document.get('pictureFolder'), tools)
    # Some frames could not be taken.
    if failed:
        # Report them.
        say(AUTOMATIC_SKIPPED + ' ' + ' '.join(failed))   # the check said so before the person agreed
        # If some chapters already have pictures, a mix cannot be saved.
        if chapter_pictures.pictured(document):
            # Refuse.
            raise ValueError('Some chapters have pictures and others cannot be given one, and a file keeps pictures for all '
                             'its chapters or none. ' + ' '.join(failed) + ' Nothing was changed.')
    # Say so when the colours of the new pictures are approximate (D-368); nothing is left out, so it is a note.
    if added and chapter_pictures.automatic_approximate(source, tools, info):
        # The shared sentence.
        say(chapter_pictures.APPROXIMATE_NOTE)
    # How many pictures were added.
    return added


# Input: original path, staged copy, document, file family, tools, callbacks and report dictionary. Output: the staged
# path. Writes the chapters with chapter_mp4.write_chapters, then checks: the web-optimised layout is kept, other
# tracks are unchanged, chapters and pictures read back as intended, and every media packet matches the original. Raises
# ValueError with "Nothing was changed." on any difference. Changes only the staged copy.
def stage_quicktime(source, staged, document, kind, tools, say=None, free_bytes=None, report=None, link_every_track=False,
                    keep_index_at_end=False):
    # Do-nothing callback if none.
    say = say or (lambda text: None)
    # Add first-frame pictures when the setting asks.
    add_automatic_pictures(source, document, kind, tools, say)
    # The chapters to write.
    rows, languages = intended_rows(document, kind)
    # The pictures to write.
    pictures = picture_bytes(document)
    # Tell the person about anything the format cannot keep.
    for note in chapters.losses_for(document, kind)[1]:
        # Show the note.
        say(note)
    # Record the copy's layout (index position); fragmented files are refused here.
    layout = chapter_mp4.layout_or_refuse(staged)
    # Chapter tracks of the original that the editor cannot show.
    unmatched = chapter_files.unmatched_chapter_tracks(source)
    # Saving would delete them, so refuse.
    if unmatched:
        # Refuse naming the languages.
        raise ValueError('This file has a chapter track in ' + ', '.join(unmatched) + ' that does not line up with the '
                         'main chapter track. The editor cannot show or keep it, and saving would delete it. Nothing '
                         'was changed.')
    # Fingerprint the non-chapter tracks before the change.
    before = chapter_mp4.other_tracks(staged)
    # Progress message.
    say('Writing the chapters into the copy…')
    # Write the chapters; the function may return a different path (a rewritten file).
    staged = chapter_mp4.write_chapters(staged, rows, languages, say, free_bytes, report, pictures, link_every_track)
    # With the web-optimised setting on and the index not in front, move it to the front (D-122).
    # keep_index_at_end is set when a later step (the library package) puts the index in front once, last (#718).
    # D-594: chapter data and pictures are appended at the end of the file, so a file that had its index in front can now have
    # its chapter track far from the picture; the pass runs then too (it does nothing when the layout is already right).
    if web_optimised.enabled() and not keep_index_at_end and (
            not library.movie_layout(staged)['fast_start'] or mp4_edits.layout_problem(staged) is not None):
        # D-122: with the setting on, a saved edit leaves the file web-optimised. The staged copy is rewritten after
        # the room check; with no room, or if it cannot be done, the layout stays and the Run Log says why.
        # Progress message.
        say('Putting the index of the copy in front of the media data and its tracks in time order (the web-optimised setting is on)…')
        # Do the rewrite; with no room or on failure the layout stays and the Run Log says why.
        result = web_optimised.optimise(staged, say=say, setting=True)
        # The caller may not want the report.
        if report is not None:
            # Hand back what was done.
            report['web_optimised'] = result
    # Progress message.
    say('Checking the copy…')
    # A file that had its index in front must still have it.
    if layout['fast_start'] and not library.movie_layout(staged)['fast_start']:
        # Refuse.
        raise ValueError('The copy lost its web-optimised layout. Nothing was changed.')
    # No other track may have changed.
    if chapter_mp4.other_tracks(staged) != before:
        # Refuse.
        raise ValueError('The other tracks of the copy changed. Nothing was changed.')
    # Read the chapters back with two readers and compare.
    verify_quicktime(staged, rows, languages, tools)
    # Compare the stored pictures with the intended ones.
    verify_pictures(staged, pictures)
    # Progress message.
    say('Checking every packet of the copy against the original…')
    # Media packets of the copy against the original.
    if packet_digest(staged, tools, True) != packet_digest(source, tools, True):
        # Refuse.
        raise ValueError('The pictures or sound of the copy differ from the original. Nothing was changed.')
    # The verified copy.
    return staged


# Input: the copy's path and the intended pictures (bytes or None per chapter). Raises ValueError unless the picture track
# holds exactly those pictures, compared by SHA-256 so large images are not held twice (D-125).
def verify_pictures(path, pictures):
    """The picture track of the copy holds exactly the intended pictures, byte for byte (D-125)."""
    # Digests of the intended pictures, None for chapters without one.
    wanted = [hashlib.sha256(data).hexdigest() if data else None for data in pictures]
    # Open the copy read-only.
    with open(path, 'rb') as file:
        # Read the movie index (the box list).
        _, _, movie = library.mp4_movie_index(file)
        # The pictures the file holds.
        found = chapter_files.mp4_chapter_pictures(file, movie)
    # Digests of the pictures found.
    got = [hashlib.sha256(data).hexdigest() if data else None for data in found]
    # Pictures were intended.
    if any(wanted):
        # Compare the lists without the Nones.
        if [w for w in wanted if w] != [g for g in got if g]:
            # Refuse.
            raise ValueError('The chapter pictures of the copy are not the pictures that were asked for. Nothing was '
                             'changed.')
    # No pictures were intended but the file has some.
    elif found:
        # Refuse.
        raise ValueError('The copy still holds chapter pictures that were taken away. Nothing was changed.')


# Input: the copy's path, the intended rows and languages, and the tools. Raises ValueError unless the file's chapters
# (count, start times within one tick, and every name in every language) equal the intended ones as read by this app,
# and the main language name and time are the same as FFprobe reads.
def verify_quicktime(path, rows, languages, tools):
    """The chapters the file now holds equal the intended ones: read by this app's reader (every language) and by
    FFprobe (the main language)."""
    # Read the copy with this app's own reader.
    document, _ = chapter_files.read_mp4(path)
    # The first set's chapters (empty if none).
    read = document['editions'][0]['chapters'] if document['editions'] else []
    # The number of chapters must match.
    if len(read) != len(rows):
        # Refuse.
        raise ValueError('The copy holds a different number of chapters than was asked for. Nothing was changed.')
    # Compare chapter by chapter.
    for chapter, (start, _, names) in zip(read, rows):
        # Start times may differ by at most one tick (rounding to the 90 kHz clock).
        if abs(chapter['start'] - start) > TICK_NS:
            # Refuse.
            raise ValueError('A chapter in the copy starts at a different time than was asked for. Nothing was changed.')
        # Names found, keyed by language tag.
        found = {entry['language']: entry['name'] for entry in chapter['names']}
        # Every language must match.
        for tag in languages:
            # Compare with the intended name in that language (tags use the case convention).
            if found.get(chapters.case_tag(tag)) != names[tag]:
                # Refuse.
                raise ValueError('A chapter name in the copy is not the name that was asked for. Nothing was '
                                 'changed.')
    # Ask FFprobe for the chapters as JSON; it reads only the main language.
    probed = json.loads(run_tool([tools['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', path]).stdout)
    # Take the list (empty if none).
    probed = probed.get('chapters', [])
    # FFprobe must see the same number.
    if len(probed) != len(rows):
        # Refuse.
        raise ValueError('FFprobe reads a different number of chapters from the copy. Nothing was changed.')
    # Compare FFprobe's reading chapter by chapter.
    for item, (start, _, names) in zip(probed, rows):
        # FFprobe's title must equal the main-language name.
        if (item.get('tags') or {}).get('title') != names[languages[0]]:
            # Refuse.
            raise ValueError('FFprobe reads a different chapter name from the copy. Nothing was changed.')
        # FFprobe's start time (decimal seconds as an exact Fraction) in nanoseconds may differ by one tick plus a microsecond.
        if abs(chapters.seconds_to_ns(chapter_files.Fraction(item['start_time'])) - start) > TICK_NS + 1000:
            # Refuse.
            raise ValueError('FFprobe reads a different chapter time from the copy. Nothing was changed.')


# ---------------------------------------------------------------- MP3, FLAC and Ogg (package C5)

# Input: text. Output: the text escaped for an FFmpeg metadata file: a backslash before '=', ';', '#' and '\' and before
# a newline.
def escape_ffmetadata(text):
    # Escape each special character, then also escape newlines.
    return ''.join('\\' + c if c in '=;#\\' else c for c in text).replace('\n', '\\\n')


# Input: the document and file family. Output: [(start ns, end ns, name)] using the main language only. If a row has no end,
# the next row's start is used (None for the last). MP3 keeps both times; the other formats keep starts only.
def sound_rows(document, kind):
    """[(start ns, end ns, name)] for a one-list sound format: the first set's top level, hidden and disabled chapters
    left out, the main language only. MP3 keeps each chapter's own start and end; the others keep starts only."""
    # The chapter rows.
    rows, languages = chapters.plain_list(document, kind)
    # The main language, 'und' if there are none.
    main = languages[0] if languages else 'und'
    # The output rows.
    result = []
    # Walk the rows with their positions.
    for number, (start, end, names) in enumerate(rows):
        # No end given.
        if end is None:
            # Use the next chapter's start, or None for the last.
            end = rows[number + 1][0] if number + 1 < len(rows) else None
        # Keep the start, end and main-language name.
        result.append((start, end, names[main]))
    # The rows.
    return result


# Input: source and target paths, rows, file family, tools and a scratch folder. Output: the FFmpeg command (a list). For
# MP3 chapters go in through an FFmetadata text file; for FLAC and Ogg they go in as Vorbis comments CHAPTERnnn and
# CHAPTERnnnNAME. FFmpeg's own chapter writers for those formats are not used (plan section 11). Side effect: for MP3
# writes chapters.ffmeta in the folder.
def sound_command(source, target, rows, kind, tools, folder):
    """The FFmpeg command that copies the sound unchanged and gives the file these chapters. FFmpeg's own Ogg and FLAC
    chapter writers are not used (they lose or mistime chapters, plan section 11): those formats get Vorbis comments."""
    # Start of the command: quiet, no keyboard input, overwrite output, read the source.
    command = [tools['ffmpeg'], '-v', 'error', '-nostdin', '-y', '-i', str(source)]
    # MP3 route.
    if kind == 'mp3':
        # The scratch metadata file.
        listing = Path(folder) / 'chapters.ffmeta'
        # The file's length, used for a missing last end time.
        end_of_file = chapter_files.probe_summary(source, tools)['duration'] or 0
        # First line of an FFmpeg metadata file.
        lines = [';FFMETADATA1']
        # One [CHAPTER] block per chapter.
        for number, (start, end, text) in enumerate(rows):
            # A chapter with no end gets the file end, or at least a millisecond (1,000,000 ns) after its start.
            end = end if end is not None else max(end_of_file, start + 1_000_000)
            # The block: time base of 1/1000 second, start and end in milliseconds (rounded by chapters.units), and the title.
            lines += ['[CHAPTER]', 'TIMEBASE=1/1000', f'START={chapters.units(start, 1000)}',
                      f'END={chapters.units(end, 1000)}',
                      f'title={escape_ffmetadata(text)}']
        # Write the file as UTF-8.
        listing.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        # Use the second input only for chapters (-map_chapters 1) and everything else from the first.
        command += ['-i', str(listing), '-map', '0', '-map_metadata', '0', '-map_chapters', '1']
    # FLAC and Ogg route.
    else:
        # Copy all streams and tags and drop FFmpeg's own chapters.
        command += ['-map', '0', '-map_metadata', '0', '-map_chapters', '-1']
        # The names of old CHAPTER comment lines, matched with a case-insensitive regular expression.
        old = [line.partition('=')[0] for line in chapter_files.vorbis_comments(source)
               if re.fullmatch(r'(?i)CHAPTER\d+(NAME)?=.*', line, re.S)]
        # Each old key once.
        for key in dict.fromkeys(old):
            # An empty value removes the old comment.
            command += ['-metadata', f'{key}=']
        # Write the new comments, numbered from 1.
        for number, (start, _, text) in enumerate(rows, 1):
            # Thousandths of a second, rounded the same way as the editor shows them (D-235).
            # CHAPTERnnn holds the time as HH:MM:SS.mmm; CHAPTERnnnNAME the title. A three-digit zero-padded number.
            command += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(chapters.saved_time(start, "flac"), 3)}',
                        '-metadata', f'CHAPTER{number:03d}NAME={text}']
    # Copy the streams unchanged, make the output reproducible (+bitexact) and write to the target.
    return command + ['-c', 'copy', '-fflags', '+bitexact', str(target)]


# Input: original path, staging folder, document, file family, tools, callbacks. Output: the staged path (a new file in
# the folder). MP3 and FLAC are rewritten by chapter_sound (only chapter frames or comments change); Ogg goes through
# FFmpeg. Checks: the chapters read back as intended, tag blocks and sound unchanged, tags and tracks equal, and every
# packet equal. Raises ValueError with "Nothing was changed." text and removes the target on most failures.
def stage_sound(source, folder, document, kind, tools, say=None, free_bytes=None):
    """MP3, FLAC and Ogg keep their tags at the start, so a chapter change rewrites the file once through FFmpeg
    (no change to the sound). Same staging, checks and publishing as every other format."""
    # Do-nothing callback.
    say = say or (lambda text: None)
    # Original size.
    size = Path(source).stat().st_size
    # Room for the rewrite.
    needed = needed_space(size)
    # Free bytes on the staging volume.
    fits, found = free_space.check(folder, needed, free_bytes)
    # Not enough room.
    if not fits:
        # Refuse.
        raise ValueError(f'There is not enough room to rewrite this file safely: it needs {gigabytes(needed)} free on '
                         f'this drive and {free_space.said(found)}. Nothing was changed.')
    # The chapters to write.
    rows = sound_rows(document, kind)
    # Tell the person about details the format drops.
    for note in chapters.losses_for(document, kind)[1]:
        # Show it.
        say(note)
    # Staged copy path.
    target = Path(folder) / Path(source).name
    # Progress message.
    say('Rewriting the file with its new chapters (the sound and every other tag are copied, not changed)…')
    # MP3 and FLAC: own writers.
    if kind in ('mp3', 'flac'):
        # Only the chapter frames or comments are rewritten; FFmpeg would drop frames and blocks it cannot carry.
        # A list of the tag blocks and sound of the original, to compare after.
        before = chapter_sound.mp3_inventory(source) if kind == 'mp3' else chapter_sound.flac_inventory(source)
        # Remove the half-written target on error.
        try:
            # MP3 only.
            if kind == 'mp3':
                # Chapters FFmpeg can show.
                shown = chapter_files.read_mp3(source, tools)['editions']
                # Count the 'CHAP' frames (ID3 chapter frames) the tag really holds.
                held = sum(1 for name, _ in chapter_sound.read_tag(chapter_sound.tag_head(source))[1] if name == 'CHAP')
                # Chapters the editor sees.
                counted = len(shown[0]['chapters']) if shown else 0
                # Frames FFmpeg cannot read would be deleted by saving.
                if counted != held:
                    # Refuse.
                    raise ValueError('This file has chapter frames that FFmpeg cannot read, so they are not shown in the '
                                     'list and saving would delete them. Nothing was changed.')
                # The file length.
                end_of_file = chapter_files.probe_summary(source, tools)['duration'] or 0
                # Rows with any missing end replaced by the file end (at least a millisecond after the start).
                filled = [(start, end if end is not None else max(end_of_file, start + 1_000_000), text)
                          for start, end, text in rows]
                # Write the new MP3 tag with its chapter frames, pictures and agreed tag loss.
                chapter_sound.write_mp3(source, target, filled, say,
                                        [chapter.get('id3Element') for chapter in chapters.plain_chapters(document)],
                                        picture_bytes(document), document.get('agreedTagLoss'))
            # FLAC.
            else:
                # Write the FLAC's Vorbis comments.
                chapter_sound.write_flac(source, target, rows)
        # Any write failure.
        except (ValueError, OSError, struct.error):
            # Remove the partial file.
            Path(target).unlink(missing_ok=True)
            # Pass the error on.
            raise
    # Ogg: FFmpeg route.
    else:
        # Ogg has no inventory comparison here (tags are compared later).
        before = None
        # The FFmpeg command.
        command = sound_command(source, target, rows, kind, tools, folder)
        # Run it, capturing output.
        result = subprocess.run(command, capture_output=True)
        # FFmpeg failed.
        if result.returncode:
            # Remove any partial file.
            target.unlink(missing_ok=True)
            # Show the tail of its message.
            raise ValueError('FFmpeg could not write the file: ' + result.stderr.decode(errors='replace').strip()[-300:])
    # Progress message.
    say('Checking the copy…')
    # Read the chapters back from the written copy.
    read = chapter_files.read_document(target, tools)[0]
    # (start, first name) for each chapter read back.
    got = [(c['start'], c['names'][0]['name'] if c['names'] else '') for c in
           (read['editions'][0]['chapters'] if read['editions'] else [])]
    # Same number and each start within one millisecond (1,000,000 ns) and same name.
    if len(got) != len(rows) or any(abs(a[0] - b[0]) > 1_000_000 or a[1] != b[2] for a, b in zip(got, rows)):
        # Remove the copy.
        target.unlink(missing_ok=True)
        # Refuse.
        raise ValueError('The chapters of the copy are not the chapters that were asked for. Nothing was changed.')
    # For MP3 check the pictures too.
    if kind == 'mp3':
        # Compare pictures and chapters with a second reader.
        verify_mp3_pictures(target, picture_bytes(document), tools)
    # Check the end times as well.
    if kind == 'mp3' and rows:
        # Whole milliseconds, rounded exactly as the writer rounded them (chapters.units, D-235).
        # End times in whole milliseconds, rounded as the writer rounded.
        ends = [chapters.units(c.get('end') or 0, 1000) for c in read['editions'][0]['chapters']]
        # Each intended end must match within one millisecond.
        if any(abs(a - chapters.units(row[1], 1000)) > 1 for a, row in zip(ends, rows) if row[1] is not None):
            # Refuse.
            raise ValueError('A chapter in the copy ends at a different time than was asked for. Nothing was changed.')
    # Inventory of the new file (MP3 or FLAC; none for Ogg).
    after = chapter_sound.mp3_inventory(target) if kind == 'mp3' else chapter_sound.flac_inventory(target) \
        if kind == 'flac' else None
    # MP3: equal apart from chapters; FLAC: exactly equal.
    if before is not None and not (chapter_sound.same_apart_from_chapters(before, after) if kind == 'mp3' else after == before):
        # Remove the copy.
        target.unlink(missing_ok=True)
        # Refuse.
        raise ValueError('A tag block or some sound of the copy differs from the original. Nothing was changed.')
    # Ogg: compare Vorbis comments other than chapters.
    if kind == 'ogg':
        # Function listing the comments that are not CHAPTER lines.
        keep = lambda path: [line for line in chapter_files.vorbis_comments(path)
                             if not re.fullmatch(r'(?i)CHAPTER\d+(NAME)?=.*', line, re.S)]
        # Compare as sorted lists.
        if sorted(keep(target)) != sorted(keep(source)):
            # Remove the copy.
            target.unlink(missing_ok=True)
            # Refuse.
            raise ValueError('A tag of the copy differs from the original (a comment was lost). Nothing was changed.')
    # True when an ID3 version 2.4 tag was written as 2.3.
    converted = kind == 'mp3' and chapter_sound.read_tag(chapter_sound.tag_head(source))[0] == 4 \
        and chapter_sound.read_tag(chapter_sound.tag_head(target))[0] == 3
    # FFprobe's list of tags and tracks for each file.
    wanted, written = sound_description(source, tools), sound_description(target, tools)
    # Version change.
    if converted:
        # A version 2.4 tag written as 2.3 has its frames compared by value (`same_apart_from_chapters`); FFmpeg's own
        # list of tags may differ where a date was split or a frame had no 2.3 form, so only the tracks are compared.
        # Compare only the tracks (reason in the comment above).
        wanted, written = wanted['streams'], written['streams']
    # Tags and tracks must be equal.
    if wanted != written:
        # Remove the copy, as the other failure paths do (the staging folder is removed too, so this only tidies).
        target.unlink(missing_ok=True)
        # Refuse.
        raise ValueError('The tags or tracks of the copy differ from the original. Nothing was changed.')
    # Progress message.
    say('Checking every packet of the copy against the original…')
    # Media must be equal.
    if packet_digest(target, tools) != packet_digest(source, tools):
        # Remove the copy, as the other failure paths do.
        target.unlink(missing_ok=True)
        # Refuse.
        raise ValueError('The sound of the copy differs from the original. Nothing was changed.')
    # The verified copy.
    return target


# Input: an MP3 path, the intended pictures and the tools. Raises ValueError unless the pictures in the chapter frames equal the intended ones
# (SHA-256) and FFprobe reads the same chapter titles (D-127).
def verify_mp3_pictures(path, pictures, tools):
    """The chapter pictures of the written MP3 are the intended ones byte for byte (read by this app's own reader), and
    FFprobe, a second reader, finds the same chapters and names (D-127)."""
    # Read the chapter frames with this app's reader.
    found = chapter_sound.read_chapters(chapter_sound.tag_head(path))
    # Digests of the intended pictures (those that exist).
    wanted = [hashlib.sha256(data).hexdigest() for data in pictures if data]
    # Digests of the pictures found.
    got = [hashlib.sha256(item['picture']).hexdigest() for item in found if item['picture']]
    # They must be equal.
    if wanted != got:
        # Refuse.
        raise ValueError('The chapter pictures of the copy are not the pictures that were asked for. Nothing was '
                         'changed.')
    # FFprobe's chapters.
    probed = json.loads(run_tool([tools['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', path]).stdout)
    # Titles must equal those this app reads.
    if [c.get('tags', {}).get('title', '') for c in probed.get('chapters', [])] != [item['title'] for item in found]:
        # Refuse.
        raise ValueError('FFmpeg does not read the same chapters from the copy. Nothing was changed.')


# Input: a sound file path and the tools. Output: {'tags': file tags lower-cased by name (without chapter, encoder tags), 'streams':
# codec, type, channels, rate for each stream (without duration_ts)} from FFprobe. Used to prove an edit changed no tag or track.
def sound_description(path, tools):
    """The tracks and the tags (without chapters and the writing program) of a sound file."""
    # Ask FFprobe for the format tags and a few stream facts as JSON.
    data = json.loads(run_tool([tools['ffprobe'], '-v', 'error', '-show_entries',
                                'format_tags:stream=codec_name,codec_type,channels,sample_rate,duration_ts:stream_tags',
                                '-of', 'json', path]).stdout)
    # Tag names folded to lower case, dropping CHAPTER tags and the encoder tag (the writing program), which legitimately differ.
    tags = {key.casefold(): value for key, value in (data.get('format', {}).get('tags') or {}).items()
            if not re.fullmatch(r'(?i)chapter\d+(name)?', key) and key.casefold() not in ('encoder', 'movie/encoder')}
    # Each stream's facts without the time length, which may change with a rewrite.
    streams = [{k: v for k, v in stream.items() if k != 'duration_ts'} for stream in data.get('streams', [])]
    # The comparable description.
    return {'tags': tags, 'streams': streams}


# Input: a finished, not yet published remux output, the edited document, tools, callbacks. Output: the number of chapters
# written. Side effects: replaces the output file with a verified edited copy made in a private staging folder.
def apply_to_output(partial, document, tools, say=None, free_bytes=None, link_every_track=False, keep_index_at_end=False):
    """Give a finished, not yet published remux output the edited chapters (Remuxing, Chapters…). The output is the
    app's own staged file, so it is changed through a second staged copy and checked like a saved file: the chapters
    equal the edited ones and nothing else changed. Returns the number of chapters written."""
    # The file to change.
    partial = Path(partial)
    # Its family.
    kind = chapter_files.family(partial)
    # Reject a malformed document.
    chapter_files.validate_shape(document)
    # Add ids.
    chapters.fill_uids(document)
    # File facts.
    info = chapter_files.probe_summary(partial, tools)
    # Resolve times without a frame resolver (the output's frame rate is used elsewhere).
    chapters.resolve_times(document, None)
    # Blocking problems.
    errors = chapters.blocking(chapters.check(document, kind, info['duration'], info['frameNs']))
    # Stop on any.
    if errors:
        # Refuse with the first problem.
        raise chapter_files.ChapterRefused(f'The edited chapters have a problem: {errors[0]["message"]}')
    # The same private folder as a saved file: one that cannot be deleted at first (a deny-delete rule, a locked flag) is
    # still removed, and one a crash left behind is swept once it is a day old.
    # Remove leftover staging folders (a day old) of earlier crashes.
    job_control.sweep_staging('.chap-', partial.parent)
    # A private staging folder next to the file, removed when the block ends.
    with job_control.staging('.chap-', partial.parent) as folder:
        # Make the verified copy.
        staged = stage(partial, Path(folder), document, kind, tools, say, free_bytes, link_every_track=link_every_track,
                       keep_index_at_end=keep_index_at_end)
        # Keep the original's attributes.
        library.copy_file_attributes(partial, staged)
        # Atomically replace the output with the finished copy.
        os.replace(staged, partial)
    # How many chapters were written.
    return chapters.count_chapters(document)


# Input: the original, a staging folder, document, file family, tools, callbacks and report. Output: the verified staged
# copy for any supported format. Raises ValueError (or another error); nothing is published.
def stage(source, folder, document, kind, tools, say=None, free_bytes=None, report=None, link_every_track=False,
          keep_index_at_end=False):
    """The verified staged copy for any format. Raises ValueError (or another error) and leaves nothing published."""
    # Sound files make their own copy.
    if kind in ('mp3', 'flac', 'ogg'):
        # Delegate.
        return stage_sound(source, folder, document, kind, tools, say, free_bytes)
    # A copy for the other families.
    staged = staged_copy(source, folder, free_bytes, say)
    # Matroska.
    if kind in ('mkv', 'webm'):
        # Delegate.
        return stage_matroska(source, staged, document, tools, say, kind == 'webm')
    # MP4 family.
    if kind in ('mp4', 'm4a', 'mov'):
        # Delegate.
        return stage_quicktime(source, staged, document, kind, tools, say, free_bytes, report, link_every_track,
                               keep_index_at_end)
    # Any other family is not supported.
    raise ValueError('Saving chapters in this kind of file is not available yet.')
