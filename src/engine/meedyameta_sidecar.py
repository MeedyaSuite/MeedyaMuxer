# Keeps what a saved file cannot hold (MKV chapter pictures) in a .meedyameta file beside it, and reads one back safely (#410, D-249, D-256).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The link between the worker's save and the .meedyameta format (meedyameta.py reads it, meedyameta_write.py writes it).

Two steps, because a save publishes the finished file and may then move the original to Trash:
  1. `prepare(...)` runs BEFORE the output is published, while the source still exists. It reads the chapter pictures of
     the source (an MP4, M4A or MOV holds them; an MKV, MKA, WebM, FLAC or Ogg file cannot, D-126 (3)) or of the chapters the
     person edited, into a private working folder, and decides from the job's `sidecar` setting whether a copy is wanted.
  2. `Plan.finish(...)` runs AFTER the output is in place. It reads the finished file (tags, chapters), builds the full
     entry for it (D-249: always a complete copy, including what the file also holds), and writes or updates the entry
     in the manifest beside it. The loss items already tell the person where the pictures are kept (D-256).

The setting (job field `sidecar`): 'always' = for every saved file (the decided default once Settings has the group,
#413), 'needed' = only when the output cannot hold something, 'ask' = never automatically. Until the app sends the
field the worker uses 'needed', so no file appears that nobody asked for and nothing can be switched off.

A sidecar failure never fails the save: the output is already in place. The note says plainly what was not kept.
Everything read from a manifest is shown only through `meedyameta.escape_text` (D-216). No network. The only programs run are
what chapter_files already runs to read the finished file and, when "Copy picture-area signals into the .meedyameta file" is on,
what display_signals runs to read the picture-area signals (FFmpeg and dovi_tool)."""
# codecs gives the strict incremental UTF-8 decoder that tells a text attachment from a binary one.
import codecs
# re recognises the statistics tags a muxer writes by itself, which are not the person's metadata.
import re
# os reads the Setting the app passes to the worker.
import os
# shutil removes the private working folder.
import shutil
# subprocess: the errors the tools of display_signals can raise.
import subprocess
# tempfile makes the private working folder.
import tempfile
# Path builds paths.
from pathlib import Path

# The chapter model (editions, chapters, names, UIDs).
import chapters
# Lists and extracts the attached files of an MKV with MKVToolNix (the same helpers a trim uses).
import trim_attachments
# The worker's own reading of chapters and pictures from a file.
import chapter_files
# The picture store the chapter documents refer to.
import chapter_pictures
# The strict reader and the writer.
import meedyameta as reader
# meedyameta_write is imported under the name `writer`; it writes the .meedyameta file.
import meedyameta_write as writer

# The three choices of the setting (spec 17.2, D-249).
MODES = ('always', 'needed', 'ask')
# The worker's default until the app sends the setting (see the module docstring).
DEFAULT_MODE = 'needed'
# Source containers that hold chapter pictures.
PICTURE_SOURCES = ('.mp4', '.m4v', '.mov', '.m4a', '.m4b')
# Output containers that cannot hold chapter pictures (D-126 (3)).
CANNOT_HOLD = ('.mkv', '.mka', '.webm', '.flac', '.ogg', '.oga', '.opus')
# Output containers that have no place for an MKV's attached files (D-371): they go into the entry instead.
NO_ATTACHMENTS = ('.mp4', '.m4v', '.mov')
# Source containers that can hold attached files.
ATTACHMENT_SOURCES = ('.mkv', '.mka', '.mk3d', '.webm')
# Container names of the format (spec 6.2) by file extension.
CONTAINERS = {'.mkv': 'matroska', '.mka': 'matroska', '.mk3d': 'matroska', '.webm': 'webm', '.mp4': 'mp4', '.m4v': 'mp4',
              '.m4a': 'mp4', '.m4b': 'mp4', '.mov': 'mov', '.mp3': 'mp3', '.flac': 'flac', '.ogg': 'ogg', '.oga': 'ogg',
              '.opus': 'ogg', '.wav': 'wav', '.aif': 'aiff', '.aiff': 'aiff', '.ts': 'mpegts', '.m2ts': 'mpegts'}
# Where a tag name comes from, by container (spec 7, `standard`).
STANDARDS = {'matroska': 'matroska', 'webm': 'matroska', 'mp4': 'mp4-ilst', 'mov': 'mp4-ilst', 'mp3': 'id3v2', 'flac': 'vorbis', 'ogg': 'vorbis'}
# Tags a muxer writes about the file's own streams: not the person's metadata, and they change with every save.
STATISTICS = re.compile(r'(?:_STATISTICS_.*|BPS|DURATION|NUMBER_OF_BYTES|NUMBER_OF_FRAMES)(?:-[A-Za-z]{2,3})?', re.I)
# The picture origins of the chapter store, in the words of spec 9.
ORIGINS = {'kept': 'kept', 'file': 'chosen', 'frame': 'grabbed', 'automatic': 'automatic'}
# Chapter start times may differ by this much between two reads of the same chapters (one millisecond, as in carry_chapter_pictures).
SLACK_NS = 1_000_000


def mode_from_job(job):
    """The sidecar mode a job asks for: its `sidecar` field when valid, else DEFAULT_MODE. Never raises."""
    # The field, if the job is a dict.
    value = job.get('sidecar') if isinstance(job, dict) else None
    # Only the three known words count.
    return value if value in MODES else DEFAULT_MODE


def keeps_chapter_pictures(mode=None):
    """True when a save with this mode keeps the chapter pictures that the output cannot hold, so the loss item may say so (D-256)."""
    # 'ask' writes nothing on its own, so the pictures are not kept.
    return (mode or DEFAULT_MODE) in ('always', 'needed')


def container_of(path):
    """The container name of the format for a file name, from its ending ('matroska', 'mp4' ...); the bare ending for others."""
    # The ending in lower case.
    ending = Path(path).suffix.lower()
    # Known, or the ending without its dot, restricted to the characters the schema allows.
    return CONTAINERS.get(ending) or (re.sub(r'[^a-z0-9-]', '', ending.lstrip('.'))[:32] or 'unknown')


def duration_ns(movie):
    """The duration in whole nanoseconds from an FFprobe result, or None. Never raises."""
    # The text FFprobe gives in seconds.
    try:
        # A decimal string such as "5400.000000".
        seconds = movie['format']['duration']
        # Exact arithmetic on the text avoids float rounding: split at the point.
        whole, _, fraction = str(seconds).partition('.')
        # Nine digits of fraction.
        return int(whole) * 1_000_000_000 + int((fraction + '000000000')[:9] or 0)
    # Missing, N/A or odd: unknown.
    except (KeyError, TypeError, ValueError):
        # No probe can state one.
        return None


def identity_of(path, movie=None):
    """The `media` block (spec 6.2) for a finished media file: name, container, size, duration and `sha256-ht4m` fingerprint."""
    # The file's own facts.
    path = Path(path)
    # Build the block through the writer's helper, which refuses a path form in the name.
    return writer.make_identity(path.name, container_of(path), path.stat().st_size, duration_ns(movie) if movie else None,
                                reader.fingerprint_file(path))


def _clean(text, limit):
    """`text` when it can be stored as UTF-8 and is at most `limit` characters, else None (a lone surrogate or a very long value is left out, not cut)."""
    # Only real strings.
    if not isinstance(text, str) or len(text) > limit:
        # Not storable.
        return None
    # A lone surrogate cannot be written as UTF-8.
    try:
        # Test the encoding.
        text.encode('utf-8')
    # Not encodable.
    except UnicodeEncodeError:
        # Leave it out.
        return None
    # Fine.
    return text


def tags_from_probe(movie, container):
    """Tag records (spec 7) for the file-level and per-track tags FFprobe reports. Statistics tags are left out.

    Input: the FFprobe dict of the FINISHED output. Output: (records, omitted) where omitted lists tags that could not be stored. Pure."""
    # The records and the omissions.
    records, omitted = [], []
    # Where the names come from.
    standard = STANDARDS.get(container)
    # One helper for both levels.
    def add(scope, tags):
        # Each tag of this level.
        for name, value in (tags or {}).items():
            # Statistics written by the muxer are not metadata.
            if STATISTICS.fullmatch(str(name)):
                # Skip.
                continue
            # Clean name and value.
            clean_name, clean_value = _clean(str(name), 256), _clean(value if isinstance(value, str) else str(value), 65536)
            # An empty or unstorable name or value is listed, not written.
            if not clean_name or clean_value is None:
                # Record why.
                omitted.append({'role': 'tag', 'reason': 'item-too-large', 'detail': 'A tag name or value is too long or cannot be stored.'})
                # Next.
                continue
            # The record.
            record = {'scope': scope, 'name': clean_name}
            # Standard only when known.
            if standard:
                # Add.
                record['standard'] = standard
            # The value, then where it came from (read from the media) and that the media holds it.
            record['values'] = [{'text': clean_value}]
            # Source.
            record['source'] = {'kind': 'file'}
            # The media file holds it (it was just read from there).
            record['inMedia'] = True
            # Keep it.
            records.append(record)
    # File-level tags.
    add({'kind': 'file'}, (movie.get('format') or {}).get('tags'))
    # Per-track tags.
    for stream in movie.get('streams') or []:
        # Only streams with a number.
        if isinstance(stream.get('index'), int):
            # Track scope.
            add({'kind': 'track', 'streamIndex': stream['index']}, stream.get('tags'))
    # The records.
    return records, omitted


def _uid_text(value):
    """A chapter or edition UID as the decimal string the format wants, or None for 'no UID' (0, missing or out of range)."""
    # Only a whole number in 1 to 2^64 - 1 is a UID.
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= reader.MAX_UID:
        # Decimal text.
        return str(value)
    # No UID.
    return None


def _names(names):
    """Localised names in the format's shape: [{'name', 'language'}], language a plausible BCP 47 tag, text at most 4096 characters; unknown members such as `country` are kept."""
    # The result.
    result = []
    # Each name.
    for entry in names or []:
        # Clean the text.
        text = _clean(entry.get('name'), 4096)
        # An unstorable name is skipped.
        if text is None:
            # Next.
            continue
        # The language tag, or 'und'.
        language = entry.get('language') or 'und'
        # Only letters, digits and hyphens (the schema's rule).
        if not isinstance(language, str) or not re.fullmatch(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*', language) or len(language) > 64:
            # Undetermined.
            language = 'und'
        # The record, with any other member kept.
        record = {'name': text, 'language': language}
        # Carry unknown members such as `country`.
        for key, value in entry.items():
            # Anything except the two known ones.
            if key not in ('name', 'language') and isinstance(value, (str, int, bool)) and not isinstance(value, float):
                # Keep it.
                record[key] = value
        # Add.
        result.append(record)
    # The list.
    return result


def _chapter(chapter, in_media_unused=None):
    """One chapter of the model in the format's shape (spec 8.2); children are converted without recursion limits issues (the model allows at most 16 levels here)."""
    # The record.
    record = {'uid': _uid_text(chapter.get('uid')), 'start': int(chapter['start']), 'end': chapter.get('end') if isinstance(chapter.get('end'), int) else None,
              'hidden': bool(chapter.get('hidden')), 'enabled': bool(chapter.get('enabled', True)), 'names': _names(chapter.get('names'))}
    # A segment UID is 32 hex digits or nothing.
    segment = chapter.get('segmentUid')
    # Keep only a well-formed one.
    record['segmentUid'] = segment.lower() if isinstance(segment, str) and re.fullmatch(r'[0-9a-fA-F]{32}', segment) else None
    # The edition UID of a linked segment.
    record['segmentEditionUid'] = _uid_text(chapter.get('segmentEditionUid'))
    # Unknown XML elements, kept verbatim when short enough.
    record['extra'] = [text for text in chapter.get('extra', []) if _clean(text, 1_048_576) is not None]
    # Children.
    record['children'] = [_chapter(child) for child in chapter.get('children', [])]
    # The record.
    return record


def editions_from_document(document):
    """The `editions` list (spec 8.1) for a chapter document of chapters.py. Pure; strings that cannot be stored are left out."""
    # One edition at a time.
    result = []
    # Each edition of the document.
    for edition in document.get('editions', []):
        # The record in spec order.
        raw = edition.get('raw')
        # Build.
        result.append({'uid': _uid_text(edition.get('uid')), 'default': bool(edition.get('default')), 'hidden': bool(edition.get('hidden')),
                       'ordered': bool(edition.get('ordered')), 'names': _names(edition.get('names')),
                       'chapters': [_chapter(chapter) for chapter in edition.get('chapters', [])],
                       'raw': raw if _clean(raw, 16_777_216) is not None else None,
                       'extra': [text for text in edition.get('extra', []) if _clean(text, 1_048_576) is not None],
                       'inMedia': True})
    # The list.
    return result


def _reference(output_chapter, edition_number, path):
    """The chapter reference of spec 8.3 for a chapter of the OUTPUT: its UID when it has one, else edition, path and start."""
    # By UID.
    uid = _uid_text(output_chapter.get('uid'))
    # A UID is the better key.
    if uid:
        # By UID.
        return {'uid': uid}
    # Otherwise by place; the schema allows 256 editions, 16 levels and 100,000 per level.
    return {'edition': edition_number, 'path': list(path), 'start': int(output_chapter['start'])}


def bare_name(name, fallback):
    """A file name that obeys spec 10 (the rules of `media.fileName`): no folder, no control character, not '.' or '..', not
    starting with '~' or a drive letter, at most 255 characters. `fallback` is used when nothing usable is left. Pure."""
    # Only the last part of any path form, whichever separator was used.
    text = re.split(r'[\\/]', str(name or ''))[-1]
    # Control characters (and the delete character) are dropped.
    text = ''.join(character for character in text if ord(character) >= 32 and ord(character) != 127).strip()
    # A lone surrogate cannot be stored.
    text = _clean(text, 100000) or ''
    # A leading '~' or a drive letter such as 'C:' is not allowed: the name is made harmless by a leading underscore.
    if text.startswith('~') or re.match(r'[A-Za-z]:', text):
        # Prefix.
        text = '_' + text
    # '.' and '..' are not names.
    if text in ('', '.', '..'):
        # Use the fallback.
        text = fallback
    # At most 255 characters.
    return text[:255]


def _is_text(path):
    """True when the whole file is strict UTF-8 text (read in chunks, so a large file is never held in memory)."""
    # The incremental decoder handles characters split between chunks.
    decoder = codecs.getincrementaldecoder('utf-8')('strict')
    # Read in 1 MiB pieces.
    with open(path, 'rb') as file:
        # Loop to the end.
        while True:
            # One piece.
            piece = file.read(1 << 20)
            # The end: finish the decoder, which refuses a cut-off character.
            if not piece:
                # Raises when the file ends inside a character.
                decoder.decode(b'', final=True)
                # All text.
                return True
            # Decode (raises UnicodeDecodeError on a bad byte).
            try:
                # Test it.
                decoder.decode(piece)
            # Not text.
            except UnicodeDecodeError:
                # Binary.
                return False


def classify_attachment(path, name, claimed_mime):
    """(mime type, role, kind) of an extracted attached file for the entry (spec 10, 11.1), told from its first bytes and its name.

    Fonts, PDF booklets, XML and NFO notes, lyrics and cue sheets are named when the bytes or the name clearly say so;
    anything else is `other`. Text is stored as text/plain with a `kind`; everything else that is not a known type is stored as
    application/octet-stream (kept, never interpreted). Never raises for a readable file."""
    # The first bytes decide the real type, never the name (spec 11.4).
    with open(path, 'rb') as file:
        # Enough for every signature.
        head = file.read(65536)
    # The type told from the bytes.
    real, _ = reader.sniff_bytes(head)
    # Lower-case name ending and the type the MKV claimed.
    ending = Path(name).suffix.lower()
    # The claim, lower case.
    claim = (claimed_mime or '').lower()
    # Fonts.
    if real in ('font/ttf', 'font/otf', 'font/woff2'):
        # A font of a known type.
        return real, 'font', None
    # A font the bytes do not show (a collection, an old format): kept as bytes, still named a font.
    if 'font' in claim or ending in ('.ttf', '.otf', '.ttc', '.woff', '.woff2', '.pfb'):
        # Octet stream.
        return 'application/octet-stream', 'font', None
    # A PDF booklet.
    if real == 'application/pdf':
        # Booklet.
        return real, 'booklet', None
    # Text: XML and NFO notes, lyrics, cue sheets and plain text.
    if real is None and head and _is_text(path):
        # An XML or NFO note (Kodi style).
        if ending in ('.nfo', '.xml') or claim in ('text/xml', 'application/xml'):
            # NFO.
            return 'text/plain', 'nfo', 'nfo-xml'
        # Lyrics.
        if ending in ('.lrc', '.ttml', '.dfxp'):
            # LRC or TTML.
            return 'text/plain', 'lyrics', 'ttml' if ending in ('.ttml', '.dfxp') else 'lrc'
        # A cue sheet.
        if ending == '.cue':
            # CUE.
            return 'text/plain', 'cue-sheet', 'cue'
        # Anything else that is text.
        return 'text/plain', 'other', 'plain'
    # Anything else: bytes, kept and never interpreted.
    return 'application/octet-stream', 'other', None


# The most attached files pulled out of one MKV, and the free space kept spare on top of their sizes (#558 item 1).
MAX_EXTRACTED_ATTACHMENTS = 200
EXTRACT_ROOM_MARGIN = 256 * 1024 * 1024


def read_attachments(source, tools, folder):
    """Extract the attached files of an MKV `source` into `folder`, one file each, and describe them.

    Returns (items, skipped): items are dicts {path, name, id, size, mime, description}; skipped are omitted records for files
    that are empty or above every ceiling (they are not extracted). Never raises: an unreadable source or a missing
    MKVToolNix gives ([], [])."""
    # Both MKVToolNix programs are needed.
    mkvmerge, mkvextract = (tools or {}).get('mkvmerge'), (tools or {}).get('mkvextract')
    # Without them nothing can be read here.
    if not mkvmerge or not mkvextract:
        # Nothing.
        return [], []
    # List, then extract only the wanted ones.
    try:
        # The list of attached files, in file order.
        listed = trim_attachments.listed(mkvmerge, source)
        # Wanted: not empty and not above the highest ceiling of any class.
        wanted, skipped = [], []
        # Each attachment.
        for item in listed:
            # Its size as mkvmerge states it.
            size = item.get('size') if isinstance(item.get('size'), int) else 0
            # An empty file cannot be an asset (spec 11, bytes of 1 or more).
            if size < 1:
                # Listed, not kept.
                skipped.append({'role': 'attachment', 'reason': 'empty', 'detail': _clean(f'Attached file "{bare_name(item.get("name"), "attachment")}" is empty.', 4096) or 'An attached file is empty.'})
            # Above even the PDF ceiling: never extracted.
            elif size > reader.CEILINGS.pdf:
                # Listed, not kept.
                skipped.append({'role': 'attachment', 'reason': 'item-too-large', 'type': 'application/octet-stream', 'bytes': size})
            # Wanted.
            else:
                # Keep.
                wanted.append(item)
        # No more than this many are pulled out in one go; the rest are listed as left out (#558 item 1).
        if len(wanted) > MAX_EXTRACTED_ATTACHMENTS:
            # The ones beyond the limit are named as not kept, and only the first ones are extracted.
            for item in wanted[MAX_EXTRACTED_ATTACHMENTS:]:
                # One record each.
                skipped.append({'role': 'attachment', 'reason': 'file-limit', 'detail': _clean(f'Attached file "{bare_name(item.get("name"), "attachment")}" was not read out, because the file holds more than {MAX_EXTRACTED_ATTACHMENTS} attached files.', 4096) or 'An attached file was not read out.'})
            # Keep the first ones only.
            wanted = wanted[:MAX_EXTRACTED_ATTACHMENTS]
        # Free space check before anything is pulled out: they go to the temporary folder, which may be on a nearly full disk.
        needed = sum(item['size'] for item in wanted if isinstance(item.get('size'), int))
        # Not enough room (the sizes plus a margin): nothing is extracted, each file is named as left out, and the original keeps them.
        if wanted and shutil.disk_usage(folder).free < needed + EXTRACT_ROOM_MARGIN:
            # One record each.
            for item in wanted:
                # Plain words.
                skipped.append({'role': 'attachment', 'reason': 'file-limit', 'detail': _clean(f'Attached file "{bare_name(item.get("name"), "attachment")}" was not read out, because there is not enough free space on this Mac. Only the original keeps it.', 4096) or 'An attached file was not read out.'})
            # Nothing to extract.
            wanted = []
        # Extract them (named by number, so a stored name never decides a path).
        paths = trim_attachments.extract(mkvextract, source, folder, wanted)
    # Anything wrong: no attachments from this source.
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        # Nothing.
        return [], []
    # The described files that really exist.
    items = []
    # Each wanted attachment.
    for item in wanted:
        # Where mkvextract put it.
        path = paths.get(item['id'])
        # Missing: not kept.
        if path is None or not Path(path).is_file():
            # Skip.
            continue
        # Describe it.
        items.append({'path': Path(path), 'id': item['id'], 'name': item.get('name') or '', 'size': Path(path).stat().st_size,
                      'mime': item.get('type') or '', 'description': item.get('description') or ''})
    # Done.
    return items, skipped


class Plan:
    """What step 1 decided and prepared, held until the output is published."""

    # Stores what step 1 decided. Inputs: `mode` (the person's setting), `document` (the chapter document or None), `folder` (the folder of picture files),
    # `owns_folder` (True when this plan made the folder and must delete it) and `source_name` (shown in messages only).
    def __init__(self, mode, document, folder, owns_folder, source_name, attachments=None, attachment_skipped=None, attachment_folder=None):
        # The setting that applies.
        self.mode = mode
        # The chapter document the pictures belong to (None when there is none).
        self.document = document
        # The folder holding the picture files `<sha256>.jpg` or `.png`.
        self.folder = folder
        # True when this plan made the folder and must remove it.
        self.owns_folder = owns_folder
        # The source's name, for messages only.
        self.source_name = source_name
        # The MKV's attached files this output cannot hold, already extracted (dicts of `read_attachments`); they go into the entry (D-371).
        self.attachments = attachments or []
        # Omitted records for attached files that were not extracted (empty or above every ceiling).
        self.attachment_skipped = attachment_skipped or []
        # The private folder holding the extracted attached files (removed by close()).
        self.attachment_folder = attachment_folder
        # The source entry's display section (spec 13.6), already shifted for a trim, to carry into the output's entry; None for none.
        self.display = None

    def close(self):
        """Remove the working folder this plan made. Safe to call twice; never touches a folder the app made."""
        # Only the folder this plan created.
        if self.owns_folder and self.folder:
            # Remove it and everything in it.
            shutil.rmtree(self.folder, ignore_errors=True)
            # Remember it is gone.
            self.folder = None
        # The attached files' folder is always the plan's own.
        if self.attachment_folder:
            # Remove it and everything in it.
            shutil.rmtree(self.attachment_folder, ignore_errors=True)
            # Remember it is gone.
            self.attachment_folder = None

    def preflight(self, staged, destination, probe):
        """Before the original is moved to the Trash: None when the .meedyameta entry can be written, or a plain sentence saying why not.

        Only chapter pictures that the output cannot hold matter here: they would exist nowhere else once the original is gone, so a
        replace that cannot keep them must not go ahead. `staged` is the finished, checked file about to be published as `destination`."""
        # Chapter pictures this output cannot hold, or attached files that MP4, M4V and MOV have no place for: each would exist nowhere else once the original is gone.
        suffix = Path(destination).suffix.lower()
        # Nothing to protect.
        if not ((self.document is not None and chapter_pictures.pictured(self.document) and suffix in CANNOT_HOLD)
                or (self.attachments and suffix in NO_ATTACHMENTS)):
            # Nothing to check.
            return None
        # Anything unexpected becomes a sentence: the caller keeps the original on any answer but None.
        try:
            # The identity the entry will have: the destination's name, the staged file's size and fingerprint.
            staged = Path(staged)
            # Build the identity record (file name, container, size, duration and fingerprint) that ties the entry to the staged media file.
            identity = writer.make_identity(Path(destination).name, container_of(staged), staged.stat().st_size,
                                            duration_ns(probe(staged)), reader.fingerprint_file(staged))
            # Ask the writer.
            return writer.preflight(Path(destination).parent, Path(destination).name, identity)
        # Could not even look.
        except (OSError, ValueError, KeyError, TypeError) as error:
            # Keep the original.
            return f'The .meedyameta file could not be checked ({error.__class__.__name__}).'

    def finish(self, destination, probe, tools, generator=None, limits=None):
        """Write the entry for the published `destination`. Returns a plain sentence for the job's log (never raises).

        probe: a function that returns the FFprobe dict of a path. tools: the chapter tools. The entry is a full copy of
        what the finished file holds (tags, chapter sets) plus the chapter pictures the file cannot hold."""
        # Any failure becomes a sentence, never an exception: the media file is already saved.
        try:
            # Do the work.
            return self._finish(Path(destination), probe, tools, generator, limits)
        # The writer refused in plain words.
        except writer.WriteRefused as refused:
            # Say what was not kept.
            return f'The .meedyameta file was not written: {refused.message}'
        # Anything unexpected about files or values.
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError,
                reader.MetaRefused) as error:
            # A short, plain note; details go to the log through the caller.
            return f'The .meedyameta file could not be written ({error.__class__.__name__}). Nothing else was changed.'

    # Does the real work of writing the .meedyameta file after the media file exists (step 2). Inputs: the finished media file's path, a function that
    # probes a file with ffprobe, the tool paths, the generator record and the size limits (or None for the defaults).
    # Output: a plain sentence for the person saying what was kept. Raises writer.WriteRefused or OSError/ValueError/KeyError/TypeError; the caller turns those into a sentence.
    def _finish(self, destination, probe, tools, generator, limits):
        # The finished file's own description.
        movie = probe(destination)
        # Its identity.
        identity = identity_of(destination, movie)
        # The container.
        container = identity['container']
        # The tags (statistics left out).
        tags, omitted = tags_from_probe(movie, container)
        # The chapters of the finished file, read back (nothing is stored: pictures are only described).
        try:
            # read_document gives the document and some facts.
            output, _ = chapter_files.read_document(destination, tools)
        # A file with unreadable chapters still gets its tags.
        except (OSError, ValueError, KeyError, TypeError):
            # No chapters to write.
            output = {'editions': []}
        # The chapter editions.
        content = {'tags': tags, 'editions': editions_from_document(output)}
        # The pictures and losses.
        assets, pictures, losses, skipped = self._pictures(output, destination.suffix.lower() in CANNOT_HOLD)
        # Add them.
        if pictures:
            # Pictures.
            content['pictures'] = pictures
        # Losses.
        if losses:
            # What the media file lacks.
            content['losses'] = losses
        # The MKV's attached files this output cannot hold (D-371).
        attached, records, attached_losses, attached_omitted = self._attached(destination, limits or reader.DEFAULT_LIMITS)
        # Add them.
        if records:
            # The assets and the attachment records.
            assets.update(attached)
            # Attachments.
            content['attachments'] = records
            # What the media file lacks, so no app drops them (D-256).
            losses = list(losses) + attached_losses
            # The losses.
            content['losses'] = losses
        # Items left out for size or because they are empty.
        omitted = omitted + attached_omitted
        # Tags that could not be stored.
        if omitted:
            # List them.
            content['omitted'] = omitted
        # Write.
        result = writer.write_entry(destination.parent, destination.name, identity, content, assets,
                                    generator=generator or {'app': 'MeedyaMuxer'}, extension={'version': 1},
                                    limits=limits or reader.DEFAULT_LIMITS)
        # The source's black-bar notes go into the output's entry when the output's picture is the one they describe (spec 13.6).
        display_sentence = self._carry_display(destination, movie, identity)
        # The sentence.
        name = Path(result.path).name
        # How many pictures were kept.
        kept = len(pictures) - sum(1 for item in result.omitted if item.get('role') == 'chapter')
        # Build the sentence.
        parts = [f'Kept a full copy of the details in {name} beside the file.']
        # Pictures.
        if losses and kept > 0:
            # Say where they are.
            parts.append(f'{kept} chapter picture(s) that {destination.suffix[1:].upper()} files cannot hold are kept there, not inside the file.')
        # Attached files.
        if records:
            # Say where they are.
            parts.append(f'{len(records)} attached file(s) that {destination.suffix[1:].upper()} files cannot hold are kept there, not inside the file.')
        # Attached files not kept.
        if attached_omitted:
            # Say plainly.
            parts.append(f'{len(attached_omitted)} attached file(s) were not kept in the .meedyameta file (too large or empty); only the original keeps them.')
        # Pictures that could not be matched to the new file's chapters.
        if skipped:
            # Say so plainly.
            parts.append(f'{skipped} chapter picture(s) were not kept: the new file has other chapters.')
        # Items left out for size (the writer's own list, without the attached files already named).
        if len(result.omitted) - len(attached_omitted) > 0:
            # Say so.
            parts.append(f'{len(result.omitted) - len(attached_omitted)} item(s) were left out because of the size limits; the file lists them.')
        # The black-bar notes.
        if display_sentence:
            # Say what happened to them.
            parts.append(display_sentence)
        # The picture-area signals of the finished file, when the Setting asks for them (spec 13.6, D-463).
        signals_sentence = self._keep_display_signals(destination, movie, identity, tools)
        # Say what happened.
        if signals_sentence:
            # Add it.
            parts.append(signals_sentence)
        # Join.
        return ' '.join(parts)

    # Puts the source's display section (self.display) into the output's entry. Inputs: the output path, its probe and its identity.
    # Output: a plain sentence for the log, or '' when there is nothing to say. Never raises: a refusal becomes a sentence.
    def _carry_display(self, destination, movie, identity):
        # Nothing to carry.
        if not self.display:
            # Silent.
            return ''
        # Only for an output with the same picture size as the notes describe.
        import display_section
        # The output's picture size.
        size = display_section.stored_size(movie)
        # A picture-changing job: the notes would not match, so they are not carried.
        if size is None or display_section._stored_of(self.display) != size:
            # Silent: nothing was kept, nothing was lost.
            return ''
        # Write the one key.
        try:
            # Changes only the display key of the entry just written.
            writer.set_display_section(destination.parent, destination.name, identity, self.display, can_replace=display_section.can_replace)
        # Refused in plain words.
        except writer.WriteRefused as refused:
            # Say so.
            return f'The black-bar notes were not carried over: {refused.message}'
        # Anything else a damaged note can cause: the media file is saved, so say so in plain words and go on.
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, reader.MetaRefused):
            # A short note without a path.
            return 'The black-bar notes were not carried over: they could not be read.'
        # Carried.
        return 'The black-bar notes from the original are kept in the .meedyameta file too.'

    # Notes the picture-area signals found in the finished output (AFD, Dolby Vision Level 5, MP4 clap, MKV crop) in its display section,
    # when "Copy picture-area signals into the .meedyameta file" is on (MEEDYA_KEEP_DISPLAY_SIGNALS=1). Inputs: the output path, its probe,
    # its identity and the tools. Output: a plain sentence for the log, or '' for nothing to say. Never raises. The output is read
    # after it was written and checked; signals are never read from the source.
    def _keep_display_signals(self, destination, movie, identity, tools):
        # Off unless the worker was told otherwise.
        if os.environ.get('MEEDYA_KEEP_DISPLAY_SIGNALS') != '1':
            # Silent.
            return ''
        # Any trouble becomes a sentence; the media file is already saved.
        try:
            # Imported here: only this step needs them.
            import display_section
            import display_signals
            # Read every picture (job time, not a sample).
            found = display_signals.read_signals(destination, movie, tools, 'full')
            # A read that did not finish is not saved: half a picture of the file is worse than none.
            if found['sampled']:
                # Say why.
                # The reader's own reason when it gave one (for example, that listing the pictures took too long).
                why = next((note for note in found.get('notes', []) if 'took longer' in note), '')
                # The plain sentence.
                return ('Picture-area signals were not noted in the .meedyameta file because they could not be read completely'
                        + (f' ({why.split(": ", 1)[-1]}).' if why else '.'))
            # Is there a section already (it may hold older signals to replace)?
            existing = display_section.existing_record(destination, identity)
            # Nothing found and nothing to replace.
            if not found['runs'] and existing is None:
                # Silent.
                return ''
            # Replace the signal runs only; confirmed stretches and unknown members stay.
            display_section.save(destination, found['runs'], display_section.SIGNAL_SOURCES, tools, movie)
        # The writer refused in plain words.
        except writer.WriteRefused as refused:
            # Say so.
            return f'Picture-area signals were not noted: {refused.message}'
        # Anything unexpected about files or values.
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, subprocess.SubprocessError,
                reader.MetaRefused):
            # A short note without a path.
            return 'Picture-area signals could not be noted in the .meedyameta file.'
        # Saved.
        return f'Noted {len(found["runs"])} picture-area signal(s) from the video in the .meedyameta file.' if found['runs'] else \
            'Cleared the picture-area signals in the .meedyameta file (the video carries none).'

    def _attached(self, destination, limits):
        """(assets, attachment records, loss records, omitted records) for the MKV's attached files this output cannot hold (D-371).

        Each one becomes an `attachments` record (spec 10, `inMedia` false) whose bytes are an asset (spec 11); a file over its size
        limit is listed in `omitted` and gets no record and no loss, so it stays 'not kept'. Identical bytes make one asset, and the
        same name, role and bytes twice make one record. Pure apart from reading the extracted files."""
        # Only for outputs with no place for attached files.
        if Path(destination).suffix.lower() not in NO_ATTACHMENTS:
            # Nothing.
            return {}, [], [], []
        # The results; `skipped` were not extracted.
        assets, records, losses, omitted = {}, [], [], list(self.attachment_skipped)
        # Records already made, to avoid a duplicate.
        made = set()
        # Each extracted file.
        for item in self.attachments:
            # A bare name that obeys spec 10.
            name = bare_name(item['name'], f'attachment-{item["id"]}')
            # The type, role and kind from the bytes and the name.
            mime, role, kind = classify_attachment(item['path'], name, item['mime'])
            # The size limit of its class.
            if item['size'] > limits.for_class(reader.size_class_of(mime, False, role)):
                # Listed, not kept.
                omitted.append({'role': role, 'reason': 'item-too-large', 'type': mime, 'bytes': item['size']})
                # Next.
                continue
            # Hash it once, in chunks.
            asset = writer.NewAsset.from_file(item['path'], mime)
            # The record.
            record = {'role': role, 'asset': asset.key, 'name': name}
            # Text has a kind.
            if kind:
                # Add.
                record['kind'] = kind
            # Where it came from, and that the media file does not hold it.
            record['origin'] = 'source'
            # The MKV's own description, when it has one.
            description = _clean(item['description'], 4096)
            # Add when present.
            if description:
                # Add.
                record['description'] = description
            # The media file lacks it.
            record['inMedia'] = False
            # The same role, bytes and name again is one record.
            if (role, asset.key, name) in made:
                # Skip.
                continue
            # Remember it.
            made.add((role, asset.key, name))
            # Identical bytes are stored once.
            assets[asset.key] = asset
            # Add the record.
            records.append(record)
            # The entry records that the media file lacks it.
            losses.append({'kind': 'attachment-left-out', 'detail': _clean(f'Attached file "{name}"', 4096) or 'Attached file', 'asset': asset.key})
        # Done.
        return assets, records, losses, omitted

    def _pictures(self, output, cannot_hold):
        """(assets, picture records, loss records, skipped count) for the chapter pictures of `self.document`, placed on the chapters of `output`."""
        # Nothing to place.
        if self.document is None:
            # Empty.
            return {}, [], [], 0
        # Chapters with a picture in the plan's document.
        pictured = chapter_pictures.pictured(self.document)
        # None.
        if not pictured:
            # Empty.
            return {}, [], [], 0
        # Both documents' chapters in document order.
        source_rows = list(chapters.every_chapter(self.document))
        # The output's.
        output_rows = list(chapters.every_chapter(output))
        # They can only be paired when they have the same shape and the same start times (within one millisecond).
        if len(source_rows) != len(output_rows) or any(
                abs(s[2]['start'] - o[2]['start']) > SLACK_NS or len(s[1]) != len(o[1]) for s, o in zip(source_rows, output_rows)):
            # Not paired: none can be placed.
            return {}, [], [], len(pictured)
        # The results.
        assets, pictures, losses = {}, [], []
        # Pair row by row.
        for number, (source_row, output_row) in enumerate(zip(source_rows, output_rows), 1):
            # The source chapter's picture description.
            picture = source_row[2].get('picture')
            # None here.
            if not picture:
                # Next.
                continue
            # The stored file.
            stored = chapter_pictures.store_path(self.folder, picture['sha256'])
            # Mime from the stored format; the writer checks the first bytes too.
            mime = 'image/png' if picture.get('format') == 'png' else 'image/jpeg'
            # The path of the file is `<sha>.jpg` whatever the format; read it in chunks and check its digest.
            asset = writer.NewAsset.from_file(stored, mime, width=picture['width'], height=picture['height'], frames=1)
            # A changed or damaged file stops the picture from being kept (never write what does not match).
            if asset.key != 'sha256:' + picture['sha256']:
                # The picture changed since it was chosen.
                raise ValueError('A chapter picture changed while it was being saved.')
            # Stored once however often it is used.
            assets[asset.key] = asset
            # Where it belongs.
            reference = _reference(output_row[2], output_row[0], output_row[1])
            # The picture record.
            record = {'role': 'chapter', 'chapter': reference, 'asset': asset.key, 'origin': ORIGINS.get(picture.get('origin'), 'kept'),
                      'inMedia': not cannot_hold}
            # Add.
            pictures.append(record)
            # A file that cannot hold it records that this entry holds the only copy.
            if cannot_hold:
                # The first name of the chapter, for the person reading the entry.
                label = next((n['name'] for n in output_row[2].get('names', []) if n.get('name')), 'no name')
                # The loss record.
                losses.append({'kind': 'chapter-pictures', 'detail': _clean(f'Picture of chapter {number} ({label})', 4096) or f'Picture of chapter {number}',
                               'asset': asset.key, 'chapter': reference})
        # The results.
        return assets, pictures, losses, 0


def prepare(source, extension, edited, mode, tools, has_display=False):
    """Step 1: decide whether a sidecar is wanted and read the chapter pictures that will go in it.

    source: the source file (still present). extension: the output's ending such as '.mkv'. edited: the chapter document the
    person edited (with its `pictureFolder`), or None. mode: 'always', 'needed' or 'ask'. tools: the chapter tools.
    has_display: True when the source has black-bar notes to carry, which count as something to keep under 'needed' (#620).
    Returns a Plan, or None when nothing is to be written. Never raises: a source whose chapters cannot be read gives no pictures."""
    # 'ask' writes nothing on its own.
    if mode not in ('always', 'needed'):
        # No plan.
        return None
    # The chapter pictures that exist.
    document, folder, owns = None, None, False
    # The person's edited chapters carry their own picture folder (made by the app; never removed here).
    if edited is not None and edited.get('pictureFolder'):
        # Use them.
        document, folder = edited, edited['pictureFolder']
    # Otherwise the source's own chapters, when it can hold pictures.
    elif Path(source).suffix.lower() in PICTURE_SOURCES:
        # A private folder for the pictures.
        folder = tempfile.mkdtemp(prefix='meedya-sidecar-')
        # Read the chapters and store their pictures there.
        try:
            # The second value (notes) is not needed.
            document, _ = chapter_files.read_mp4(source, folder)
            # The plan owns the folder.
            owns = True
        # Unreadable chapters: no pictures; remove the folder now.
        except (OSError, ValueError, KeyError, TypeError):
            # Clean up.
            shutil.rmtree(folder, ignore_errors=True)
            # Nothing to keep.
            document, folder = None, None
        # Any other failure while reading: still clean up, then let it go.
        except BaseException:
            # Clean up.
            shutil.rmtree(folder, ignore_errors=True)
            # Re-raise.
            raise
    # Attached files of an MKV that MP4, M4V and MOV have no place for (D-371): read into a private folder of their own.
    attached, skipped, attached_folder = [], [], None
    # Only for those outputs and a Matroska source.
    if extension.lower() in NO_ATTACHMENTS and Path(source).suffix.lower() in ATTACHMENT_SOURCES:
        # A private folder.
        attached_folder = tempfile.mkdtemp(prefix='meedya-attachments-')
        # Read them (never raises).
        attached, skipped = read_attachments(source, tools, attached_folder)
        # None found: remove the folder at once.
        if not attached and not skipped:
            # Clean up.
            shutil.rmtree(attached_folder, ignore_errors=True)
            # None.
            attached_folder = None
    # Are there chapter pictures that this output cannot hold?
    pictured = bool(document and chapter_pictures.pictured(document))
    # 'needed': only when something would otherwise be lost.
    if mode == 'needed' and not ((pictured and extension.lower() in CANNOT_HOLD) or attached or skipped or has_display):
        # Nothing to keep; remove any folder made.
        if owns:
            # Clean up.
            shutil.rmtree(folder, ignore_errors=True)
        # No plan.
        return None
    # The plan.
    return Plan(mode, document if pictured else None, folder, owns, Path(source).name, attached, skipped, attached_folder)


# ----------------------------------------------------------------------------------------------- the safe summary for the app
def summary(manifest_path, identity=None, folder_names=()):
    """A JSON-safe dict describing the manifest at `manifest_path` for the app (`--meedyameta-read`), or why it was refused.

    Every string that came from the file passes through escape_text, so it can be shown, logged or printed on a worker line
    without being able to forge one (D-216). Nothing is written, fetched or executed. identity: the `media` block of the
    media file the person opened, to say which entry applies (and whether the entry is stale)."""
    # Open strictly.
    try:
        # Context manager closes the file.
        with reader.open_manifest(manifest_path) as manifest:
            # The base facts.
            result = {'ok': True, 'readOnly': manifest.read_only,
                      'readOnlyMessage': reader.REASON_TEXT.get(manifest.read_only) if manifest.read_only else None,
                      'schemaVersion': reader.escape_text(manifest.doc.get('schemaVersion'), 16), 'files': manifest.display_names(),
                      'entries': [], 'itemProblems': [], 'notes': []}
            # A newer file shows only who wrote it and for which files.
            if manifest.read_only == 'newer-major':
                # Done.
                return result
            # Each entry's counts.
            for entry in manifest.entries:
                # One record.
                result['entries'].append({'fileName': reader.escape_text(entry['media']['fileName'], 255),
                                          'container': reader.escape_text(entry['media']['container'], 32),
                                          'sizeBytes': entry['media']['sizeBytes'],
                                          'generator': reader.escape_text(entry['generator'].get('app', ''), 128),
                                          'written': reader.escape_text(entry['written'], 20),
                                          'counts': {name: len(entry.get(name, ())) for name in ('tags', 'editions', 'pictures', 'attachments', 'losses', 'omitted')}})
            # Which entry applies to the media file the person opened.
            if identity is not None:
                # Match.
                found = manifest.match(identity, folder_names)
                # The answer and the notes.
                result['match'] = {'result': found.result, 'entryId': found.entry['entryId'] if found.entry else None,
                                   'notes': list(found.notes),
                                   'differ': [[reader.escape_text(name, 255), [reader.escape_text(w, 64) for w in what]]
                                              for name, what in found.detail.get('entries-differ', [])]}
            # Each item that is not usable, with its reason in plain words.
            for where, key, reason in manifest.item_report():
                # One problem.
                result['itemProblems'].append({'where': reader.escape_text(where, 200), 'reason': reason, 'message': reader.REASON_TEXT.get(reason, reason)})
            # Done.
            return result
    # The file is refused as a whole.
    except reader.MetaRefused as refused:
        # With its reason and a plain message.
        return {'ok': False, 'reason': refused.reason, 'message': refused.message}
    # No file there.
    except FileNotFoundError:
        # Plain.
        return {'ok': False, 'reason': 'missing', 'message': 'There is no .meedyameta file.'}
    # Not readable by this user.
    except OSError:
        # Plain.
        return {'ok': False, 'reason': 'unreadable', 'message': 'The .meedyameta file could not be read.'}
