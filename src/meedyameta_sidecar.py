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
Everything read from a manifest is shown only through `meedyameta.escape_text` (D-216). No network, no program is run
except what chapter_files already runs to read the finished file."""
# re recognises the statistics tags a muxer writes by itself, which are not the person's metadata.
import re
# shutil removes the private working folder.
import shutil
# tempfile makes the private working folder.
import tempfile
# Path builds paths.
from pathlib import Path

# The chapter model (editions, chapters, names, UIDs).
import chapters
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


class Plan:
    """What step 1 decided and prepared, held until the output is published."""

    # Stores what step 1 decided. Inputs: `mode` (the person's setting), `document` (the chapter document or None), `folder` (the folder of picture files),
    # `owns_folder` (True when this plan made the folder and must delete it) and `source_name` (shown in messages only).
    def __init__(self, mode, document, folder, owns_folder, source_name):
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

    def close(self):
        """Remove the working folder this plan made. Safe to call twice; never touches a folder the app made."""
        # Only the folder this plan created.
        if self.owns_folder and self.folder:
            # Remove it and everything in it.
            shutil.rmtree(self.folder, ignore_errors=True)
            # Remember it is gone.
            self.folder = None

    def preflight(self, staged, destination, probe):
        """Before the original is moved to the Trash: None when the .meedyameta entry can be written, or a plain sentence saying why not.

        Only chapter pictures that the output cannot hold matter here: they would exist nowhere else once the original is gone, so a
        replace that cannot keep them must not go ahead. `staged` is the finished, checked file about to be published as `destination`."""
        # No pictures to keep, nothing to protect.
        if self.document is None or not chapter_pictures.pictured(self.document) or Path(destination).suffix.lower() not in CANNOT_HOLD:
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
        except (OSError, ValueError, KeyError, TypeError) as error:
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
        # Tags that could not be stored.
        if omitted:
            # List them.
            content['omitted'] = omitted
        # Write.
        result = writer.write_entry(destination.parent, destination.name, identity, content, assets,
                                    generator=generator or {'app': 'MeedyaMuxer'}, extension={'version': 1},
                                    limits=limits or reader.DEFAULT_LIMITS)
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
        # Pictures that could not be matched to the new file's chapters.
        if skipped:
            # Say so plainly.
            parts.append(f'{skipped} chapter picture(s) were not kept: the new file has other chapters.')
        # Items left out for size.
        if result.omitted:
            # Say so.
            parts.append(f'{len(result.omitted)} item(s) were left out because of the size limits; the file lists them.')
        # Join.
        return ' '.join(parts)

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


def prepare(source, extension, edited, mode, tools):
    """Step 1: decide whether a sidecar is wanted and read the chapter pictures that will go in it.

    source: the source file (still present). extension: the output's ending such as '.mkv'. edited: the chapter document the
    person edited (with its `pictureFolder`), or None. mode: 'always', 'needed' or 'ask'. tools: the chapter tools.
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
    # Are there chapter pictures that this output cannot hold?
    pictured = bool(document and chapter_pictures.pictured(document))
    # 'needed': only when something would otherwise be lost.
    if mode == 'needed' and not (pictured and extension.lower() in CANNOT_HOLD):
        # Nothing to keep; remove any folder made.
        if owns:
            # Clean up.
            shutil.rmtree(folder, ignore_errors=True)
        # No plan.
        return None
    # The plan.
    return Plan(mode, document if pictured else None, folder, owns, Path(source).name)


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
