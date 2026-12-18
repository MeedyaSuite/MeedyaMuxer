# The writer for .meedyameta sidecar files: one entry for one media file, unknown members kept, atomic (#408, D-248 to D-263).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Writes a `.meedyameta` file (docs/specs/meedyameta.md sections 6.4, 13, 15 to 17), the counterpart of meedyameta.py.

A writer acting for one media file changes ONLY that file's entry (spec 6.4). Everything else is written back as it was
read: the other entries byte for byte (their bytes are copied straight from the old file), unknown members inside the
entry's own objects (carried across by the keys of spec 13.3), unknown top-level sections, other apps' extensions,
and every asset that anything still refers to (spec 13.4). `schemaVersion` is never lowered (spec 5.2).

What it does in order (`write_entry`):
  1. If a manifest already exists, read it with the strict reader. A file that cannot be read, is read-only (newer major
     version, `mustUnderstand`) or has two entries for this media file is NEVER overwritten: the write is refused in plain words.
  2. Choose the entry to replace (the one that described the media file before it changed, else the one that describes it
     now) or add a new one (at most 64 entries).
  3. Apply the writer's size limits (spec 15.1): an item over its limit is left out and listed in the entry's `omitted`
     list; when the whole file would pass its limit, items are added in the order of spec 17.7.
  4. Stream the new file into a temporary file in the same folder: metadata first, `assets` last, base64 written in chunks,
     so memory stays near one chunk (spec 17.6). Flush it to disk.
  5. Read the temporary file back with the strict reader and check every item it holds before it is put in place.
  6. Publish: a NEW manifest with `library_metadata.publish_file` (a hard link or rename that never replaces anything,
     D-147); a CHANGED manifest only after checking the old file still has the size and SHA-256 that were read (spec 17.5),
     then one atomic replace. Never through a link.

Nothing personal is written: no folder, user, computer or account name (spec 20). The module runs no program and uses
no network. Python 3.9, standard library only.
"""
# copy.deepcopy makes the independent copy of an entry that set_analysis_block changes.
import copy
# base64 turns binary items into the text the format stores (https://docs.python.org/3/library/base64.html).
import base64
# datetime formats the UTC time stamp.
import datetime
# fcntl gives F_FULLFSYNC, which asks macOS to push data all the way to the drive.
import fcntl
# hashlib gives SHA-256 for item keys.
import hashlib
# json writes the metadata part (the data strings are written by hand, in chunks).
import json
# os gives the low-level calls for the temporary file and the replace.
import os
# secrets makes the random entry ids and temporary names (a name must not be guessable by another program).
import secrets
# stat reads the mode of the old file so a replacement keeps it.
import stat
# unicodedata normalises the stored file name to NFC.
import unicodedata
# Path is used for the folder and file names.
from pathlib import Path

# The strict reader: used to read an existing manifest and to check what was just written.
import meedyameta as reader

# This writer's own extension key at file level and in each entry it writes (spec 13.2).
OWN_EXTENSION = 'com.meedyasuite.muxer'
# The schema version this writer writes.
OWN_VERSION = (1, 0)
# Bytes of base64 written per step: a multiple of 3 decoded bytes so no step ends in padding.
WRITE_BYTES = 3 * 262_144
# Room kept for the `omitted` records and the time stamps when the whole-file limit is worked out.
SLACK = 65_536
# How often a write starts again because someone changed the manifest meanwhile (spec 17.5).
ATTEMPTS = 3
# The members of each object this version knows (from the schema): anything else is carried across (spec 13.3).
_KINDS = ('entry', 'media', 'tag', 'edition', 'chapter', 'picture', 'attachment')


class WriteRefused(Exception):
    """The manifest was not written. `reason` is a short code, `message` plain words that end by saying nothing was changed."""

    # Store the code and the sentence for the person; the first line of the docstring explains them.
    def __init__(self, reason, message):
        # The code, for tests and logs.
        self.reason = reason
        # The sentence for a person.
        self.message = message
        # Python's Exception wants the text too.
        super().__init__(message)


class NewAsset:
    """One binary item to store: its bytes (held in memory, or a file read in chunks), claimed type and picture claims.

    Make one with `NewAsset.from_bytes` or `NewAsset.from_file`; `key` is the `sha256:` key the entry refers to it by."""

    # Stores the key, mime type, decoded size and claims, plus the optional data, path and head arguments exactly as given.
    def __init__(self, key, mime, size, claims, data=None, path=None, head=b''):
        # The key: `sha256:` plus the hex SHA-256 of the bytes.
        self.key = key
        # The claimed media type.
        self.mime = mime
        # Decoded length in bytes.
        self.size = size
        # width, height, frames, durationNs where known.
        self.claims = claims
        # The bytes, when held in memory.
        self.data = data
        # The file, when streamed.
        self.path = path
        # The first bytes, for the type check.
        self.head = head

    @classmethod
    def from_bytes(cls, data, mime, **claims):
        """An item held in memory. Pure."""
        # The key from the bytes.
        key = 'sha256:' + hashlib.sha256(data).hexdigest()
        # Build it.
        return cls(key, mime, len(data), claims, data=bytes(data), head=bytes(data[:65536]))

    @classmethod
    def from_file(cls, path, mime, **claims):
        """An item read from a file in chunks (the file is hashed now and again as it is written, so a change in between is caught)."""
        # Hash while reading the first bytes.
        digest = hashlib.sha256()
        # Count the bytes.
        size = 0
        # The first bytes.
        head = b''
        # Read the file in chunks.
        with open(path, 'rb') as file:
            # Loop until the end.
            while True:
                # A chunk.
                piece = file.read(WRITE_BYTES)
                # The end.
                if not piece:
                    # Stop.
                    break
                # The first chunk gives the head.
                if not head:
                    # Keep the start.
                    head = piece[:65536]
                # Hash it.
                digest.update(piece)
                # Count it.
                size += len(piece)
        # Build it.
        return cls('sha256:' + digest.hexdigest(), mime, size, claims, path=str(path), head=head)

    def chunks(self):
        """Yield the decoded bytes in pieces of WRITE_BYTES and verify the digest at the end (raises WriteRefused if it changed)."""
        # Hash again as the bytes go out.
        digest = hashlib.sha256()
        # Bytes in memory.
        if self.data is not None:
            # Walk the bytes in steps.
            for at in range(0, len(self.data), WRITE_BYTES):
                # One piece.
                piece = self.data[at:at + WRITE_BYTES]
                # Hash it.
                digest.update(piece)
                # Hand it over.
                yield piece
        # A file.
        else:
            # Open it again.
            with open(self.path, 'rb') as file:
                # Loop until the end.
                while True:
                    # A piece.
                    piece = file.read(WRITE_BYTES)
                    # The end.
                    if not piece:
                        # Stop.
                        break
                    # Hash it.
                    digest.update(piece)
                    # Hand it over.
                    yield piece
        # The bytes must still be the ones that were hashed first.
        if 'sha256:' + digest.hexdigest() != self.key:
            # The source changed while it was being written.
            raise WriteRefused('source-changed', 'A picture or item changed while it was being saved, so the .meedyameta file was not written. Nothing was changed.')


class WriteResult:
    """What a successful write did."""

    # Plain record.
    __slots__ = ('path', 'action', 'entry_id', 'omitted', 'size', 'assets')

    # Fills each slot from the keyword arguments, as the Facts class in meedyameta.py does.
    def __init__(self, **found):
        # Fill every slot.
        for name in self.__slots__:
            # Set it.
            setattr(self, name, found.get(name))


# ----------------------------------------------------------------------------------------------- helpers
def now_stamp(now=None):
    """The time as spec 3.7 writes it: UTC, `2026-12-07T15:00:00Z`. `now` is a datetime or None for the present time."""
    # The present time in UTC when none is given.
    now = now or datetime.datetime.now(datetime.timezone.utc)
    # Format without fractions.
    return now.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def make_identity(file_name, container, size, duration_ns, fingerprint, **optional):
    """The `media` block for a media file (spec 6.2). Optional members: sha256, segmentUid, contentDigest, streams.

    The name is stored in Unicode normalisation form C and must be a bare name; a path form raises ValueError."""
    # NFC, so the stored name compares equal whatever form macOS used.
    name = unicodedata.normalize('NFC', file_name)
    # A bare name only (no folder, no control characters), checked with the schema's own rule.
    if '/' in name or '\\' in name or any(ord(c) < 32 or ord(c) == 127 for c in name) or name in ('.', '..') or not 0 < len(name) <= 255:
        # Never write a path.
        raise ValueError('The media file name is not a bare file name.')
    # The required members in spec order.
    identity = {'fileName': name, 'container': container, 'sizeBytes': size, 'durationNs': duration_ns,
                'fingerprint': {'algorithm': 'sha256-ht4m', 'value': fingerprint}}
    # Optional members, only when given.
    for member in ('sha256', 'segmentUid', 'contentDigest', 'streams'):
        # Add what the caller has.
        if optional.get(member) is not None:
            # Keep spec order.
            identity[member] = optional[member]
    # The identity.
    return identity


def _bytes_of_base64(size):
    """The number of base64 characters that hold `size` bytes (spec 11.2)."""
    # Four characters for each started group of three bytes.
    return 4 * ((size + 2) // 3)


def _carry(old, new, kind):
    """Copy the members of `old` that this version does not know (not in the schema for `kind`) into `new` when it has no such member."""
    # The known names for this kind of object, from the schema.
    known = _known(kind)
    # Each member of the old object.
    for name, value in old.items():
        # Unknown, and the new object has none of that name.
        if name not in known and name not in new:
            # Keep it, in the order it had.
            new[name] = value


# Known member names per kind, from the schema, filled on first use.
_KNOWN = {}


def _known(kind):
    """The set of member names the schema lists for an object kind."""
    # Fill the table on first use.
    if not _KNOWN:
        # The schema's definitions.
        defs = reader._schema()['$defs']
        # One set per kind.
        for name in _KINDS:
            # The `properties` of the definition.
            _KNOWN[name] = set(defs[name]['properties'])
    # The set.
    return _KNOWN[kind]


def _key_json(value):
    """A stable text for a value, used as part of a matching key."""
    # Sorted keys, so the same data gives the same text.
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _carry_entry(old, new):
    """Carry the unknown members of the old entry's objects into the new entry's matching objects (spec 13.3)."""
    # The entry itself and its media block.
    _carry(old, new, 'entry')
    # The media block.
    _carry(old['media'], new['media'], 'media')
    # Tags match by scope, name and standard.
    olds = {(_key_json(t['scope']), t['name'], t.get('standard')): t for t in old.get('tags', ())}
    # Walk the new tags.
    for tag in new.get('tags', ()):
        # The matching old tag, if any.
        match = olds.get((_key_json(tag['scope']), tag['name'], tag.get('standard')))
        # Carry its unknown members.
        if match:
            # Copy.
            _carry(match, tag, 'tag')
    # Editions match by uid (or by position when there is none); chapters by uid (or by path).
    for index, edition in enumerate(new.get('editions', ())):
        # The old edition: by uid, else by index.
        candidates = old.get('editions', ())
        # Look for the same uid first.
        match = next((e for e in candidates if edition['uid'] is not None and e['uid'] == edition['uid']), None)
        # No uid: same position.
        if match is None and edition['uid'] is None and index < len(candidates) and candidates[index]['uid'] is None:
            # Use the one at the same place.
            match = candidates[index]
        # Carry the edition's own unknown members and walk its chapters.
        if match:
            # Copy.
            _carry(match, edition, 'edition')
            # Chapters.
            _carry_chapters(match.get('chapters', ()), edition.get('chapters', ()), ())
    # Pictures match by role, variant, chapter and asset.
    olds = {(p['role'], p.get('variant'), _key_json(p.get('chapter')), p['asset']): p for p in old.get('pictures', ())}
    # Walk the new pictures.
    for picture in new.get('pictures', ()):
        # The matching old picture.
        match = olds.get((picture['role'], picture.get('variant'), _key_json(picture.get('chapter')), picture['asset']))
        # Carry.
        if match:
            # Copy.
            _carry(match, picture, 'picture')
    # Attachments match by role and asset.
    olds = {(a['role'], a['asset']): a for a in old.get('attachments', ())}
    # Walk the new attachments.
    for attachment in new.get('attachments', ()):
        # The matching old one.
        match = olds.get((attachment['role'], attachment['asset']))
        # Carry.
        if match:
            # Copy.
            _carry(match, attachment, 'attachment')
    # Other apps' extensions are kept exactly; this writer's own key is replaced by what it wrote.
    if old.get('extensions'):
        # Start from the old ones, without our own key.
        merged = {k: v for k, v in old['extensions'].items() if k != OWN_EXTENSION}
        # Our own key: what this write supplies, else what this app wrote last time (never dropped silently).
        if OWN_EXTENSION in old['extensions']:
            # Keep the old value first.
            merged[OWN_EXTENSION] = old['extensions'][OWN_EXTENSION]
        # Add the new ones (our own replaces the old).
        merged.update(new.get('extensions') or {})
        # Put the result in the new entry, keeping the position of `extensions` last.
        new.pop('extensions', None)
        # Only when there is something.
        if merged:
            # Store.
            new['extensions'] = merged


def _carry_chapters(old_list, new_list, path):
    """Match chapters by uid (or by their path when they have none) and carry unknown members, recursively and without recursion depth issues (at most 16 levels)."""
    # Index the old chapters by uid, or by path.
    for index, chapter in enumerate(new_list):
        # The path of this chapter.
        here = path + (index,)
        # The old chapter with the same uid, else the one at the same place when neither has a uid.
        match = next((c for c in old_list if chapter['uid'] is not None and c['uid'] == chapter['uid']), None)
        # No uid: the same position.
        if match is None and chapter['uid'] is None and index < len(old_list) and old_list[index]['uid'] is None:
            # Same place.
            match = old_list[index]
        # Carry.
        if match:
            # Copy the chapter's unknown members.
            _carry(match, chapter, 'chapter')
            # And its children's.
            _carry_chapters(match.get('children', ()), chapter.get('children', ()), here)


def _strings(value):
    """Every string inside a JSON-like value, member NAMES as well as values (spec 13.4), found without recursion (a manifest is at most 64 levels deep, but be safe)."""
    # Explicit stack.
    todo = [value]
    # Walk.
    while todo:
        # Take one.
        item = todo.pop()
        # A string: hand it over.
        if isinstance(item, str):
            # Yield it.
            yield item
        # A container: queue its parts. Member names count too, because another program may use an asset key as a name (spec 13.4).
        elif isinstance(item, dict):
            # The names, then the values.
            todo.extend(item.keys())
            # The values.
            todo.extend(item.values())
        # An array.
        elif isinstance(item, list):
            # Items.
            todo.extend(item)


def _fsync(descriptor):
    """Flush a file to the drive. F_FULLFSYNC on macOS asks the drive itself; fsync is the fallback."""
    # Try the strong form first.
    try:
        # Not every file system supports it.
        fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)
    # Fall back.
    except (OSError, AttributeError):
        # Ordinary fsync.
        os.fsync(descriptor)


def _publish(temp, destination):
    """Put a NEW file in place without ever replacing anything: a hard link or rename (library_metadata.publish_file, D-147)."""
    # Imported here so that reading a manifest never loads the large library module.
    import library_metadata
    # Raises FileExistsError when the name is taken.
    library_metadata.publish_file(temp, destination)


# ----------------------------------------------------------------------------------------------- the entry
def _vet_new_asset(asset):
    """None when a new item may be written, else the reason (`type-not-allowed`) it is left out. Checks the claimed type and the first bytes."""
    # The type must be on the allow-list.
    if asset.mime not in reader.ALLOWED_TYPES or asset.mime == 'image/svg+xml':
        # SVG is only ever written after the allow-list cleaner (D-132), which this writer does not run.
        return 'type-not-allowed'
    # GIF and TIFF are allowed only for pictures copied from a file; the caller decides, so they are left out here.
    if asset.mime in reader.CARRIED_ONLY:
        # Keep the caller honest.
        return None
    # The first bytes must say the same as the claim (text and octet-stream have no signature).
    if asset.mime not in ('application/octet-stream', 'text/plain'):
        # Tell the real type.
        real, _ = reader.sniff_bytes(asset.head)
        # It must match.
        if real != asset.mime:
            # Not what it says it is.
            return 'type-not-allowed'
    # Fine.
    return None


def _build_entry(identity, content, entry_id, generator, stamp, extension):
    """The new entry dict in the member order of spec 6.1. `content` holds the optional lists: tags, editions, pictures, attachments, losses, omitted."""
    # The required members.
    entry = {'entryId': entry_id, 'media': identity, 'generator': generator, 'written': stamp}
    # The optional lists, in spec order, only when they hold something.
    for section in ('tags', 'editions', 'pictures', 'attachments', 'losses', 'omitted'):
        # Add it.
        if content.get(section):
            # Keep the caller's list as is.
            entry[section] = content[section]
    # This writer's own per-entry data.
    if extension:
        # One key.
        entry['extensions'] = {OWN_EXTENSION: extension}
    # The entry.
    return entry


def _apply_limits(content, new_assets, limits, pool_keys):
    """Leave out new items over their size limit (spec 15.1) and record each in `omitted`. Returns the new content dict.

    An item is a picture, an attachment, or a binary tag value that refers to one of the new assets. Items that refer to
    an asset already in the file (`pool_keys`) cost nothing and are kept. The caller's lists are not changed."""
    # The omitted records, starting from any the caller already made.
    omitted = list(content.get('omitted', ()))
    # The result lists.
    result = dict(content)

    # Why a new asset cannot be written, or None.
    def refusal(key, role):
        # An asset already in the file, or none of ours: nothing to check.
        asset = new_assets.get(key)
        # Not one of ours.
        if asset is None:
            # Allowed.
            return None
        # The type check.
        problem = _vet_new_asset(asset)
        # A kind that must not be written.
        if problem:
            # Report it.
            return problem
        # The class and its limit.
        size_class = reader.size_class_of(asset.mime, (asset.claims.get('frames') or 1) > 1, role)
        # Over it.
        if asset.size > limits.for_class(size_class):
            # Too large.
            return 'item-too-large'
        # Fine.
        return None

    # A record for the omitted list.
    def note(role, key, reason):
        # The asset, if it is ours.
        asset = new_assets.get(key)
        # The record.
        record = {'role': role, 'reason': reason}
        # Type and size help a person understand.
        if asset is not None:
            # Add them.
            record['type'] = asset.mime
            # The size.
            record['bytes'] = asset.size
        # Add it to the list.
        omitted.append(record)

    # Pictures: the asset and, for animated art, its still.
    pictures = []
    # Walk them.
    for picture in content.get('pictures', ()):
        # Why not, for the picture's own bytes.
        reason = refusal(picture['asset'], picture['role'])
        # Left out.
        if reason:
            # Record it.
            note(picture['role'], picture['asset'], reason)
            # Next.
            continue
        # An animated cover whose still cannot be written loses the link to it but keeps the animation.
        if 'still' in picture and refusal(picture['still'], 'cover-front'):
            # Copy without the still.
            picture = {k: v for k, v in picture.items() if k != 'still'}
        # Keep it.
        pictures.append(picture)
    # Store.
    result['pictures'] = pictures
    # Attachments.
    attachments = []
    # Walk them.
    for attachment in content.get('attachments', ()):
        # Why not.
        reason = refusal(attachment['asset'], attachment['role'])
        # Left out.
        if reason:
            # Record it.
            note(attachment['role'], attachment['asset'], reason)
            # Next.
            continue
        # Keep it.
        attachments.append(attachment)
    # Store.
    result['attachments'] = attachments
    # Binary tag values.
    tags = []
    # Walk the tags.
    for tag in content.get('tags', ()):
        # Keep each value that is text or an acceptable asset.
        values = []
        # Each value.
        for value in tag['values']:
            # A binary value.
            reason = refusal(value['asset'], 'tag') if 'asset' in value else None
            # Left out.
            if reason:
                # Record it.
                note('tag', value['asset'], reason)
                # Next.
                continue
            # Keep it.
            values.append(value)
        # A tag with no value left is dropped.
        if values:
            # Copy with the kept values.
            tags.append(dict(tag, values=values) if len(values) != len(tag['values']) else tag)
    # Store.
    result['tags'] = tags
    # The omitted list.
    result['omitted'] = omitted
    # The new content.
    return result


def _item_groups(content):
    """[(group, order, kind, index, keys)] for every item that refers to an asset, for the file-limit order of spec 17.7.

    group 0 = items the media file does NOT hold (inMedia false or unknown: this entry holds the only copy), group 1 = items it also holds."""
    # Collected items.
    items = []
    # Running order in the document.
    order = 0
    # Pictures.
    for index, picture in enumerate(content.get('pictures', ())):
        # Assets used.
        keys = [picture['asset']] + ([picture['still']] if 'still' in picture else [])
        # Group by inMedia.
        items.append((1 if picture.get('inMedia') is True else 0, order, 'pictures', index, keys))
        # Next position.
        order += 1
    # Attachments.
    for index, attachment in enumerate(content.get('attachments', ())):
        # Group by inMedia.
        items.append((1 if attachment.get('inMedia') is True else 0, order, 'attachments', index, [attachment['asset']]))
        # Next position.
        order += 1
    # Tags with binary values.
    for index, tag in enumerate(content.get('tags', ())):
        # Their assets.
        keys = [v['asset'] for v in tag['values'] if 'asset' in v]
        # Only tags that have some.
        if keys:
            # Group by inMedia.
            items.append((1 if tag.get('inMedia') is True else 0, order, 'tags', index, keys))
            # Next position.
            order += 1
    # The list.
    return items


# ----------------------------------------------------------------------------------------------- streaming the file
def _dump(value, level):
    """JSON text for a value, indented to nest at `level` (two spaces per level), as UTF-8 bytes, with no NaN and no ASCII escaping."""
    # Serialise with two-space indentation.
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    # Indent every line after the first to the level.
    text = text.replace('\n', '\n' + '  ' * level)
    # Bytes; a lone surrogate in a string raises UnicodeEncodeError, handled by the caller.
    return text.encode('utf-8')


def _write_asset(out, key, record, source):
    """Write one asset member `"key": {...}` at level 2, with its `data` last. `source` is a NewAsset, or a (Manifest, DataRef) pair to copy, or None for an item with no data."""
    # The member name.
    out.write(b'    ' + json.dumps(key).encode('ascii') + b': ')
    # An item with no data (the reserved external form): written as it is.
    if source is None:
        # The whole record.
        out.write(_dump(record, 2))
        # Done.
        return
    # The record without its data string.
    head = {k: v for k, v in record.items() if k != 'data'}
    # Serialise it; the closing brace is removed so `data` can be added last.
    text = _dump(head, 2)
    # It must end with a newline, two spaces per level and the brace.
    assert text.endswith(b'\n    }')
    # Write everything but the brace, then the data member.
    out.write(text[:-6])
    # The data string opens.
    out.write(b',\n      "data": "')
    # A new item: encode in chunks.
    if isinstance(source, NewAsset):
        # Each piece is a multiple of 3 bytes, so no piece ends in padding except the last.
        for piece in source.chunks():
            # Encode and write.
            out.write(base64.b64encode(piece))
    # An old item: copy its characters from the old file, checking each piece is plain base64.
    else:
        # The old manifest and the place of the data.
        manifest, ref = source
        # Position and copy in chunks.
        manifest._file.seek(ref.offset)
        # Characters left.
        left = ref.length
        # Loop.
        while left > 0:
            # A piece.
            piece = manifest._file.read(min(left, reader.DECODE_CHARS))
            # The old file shrank.
            if not piece:
                # Refuse.
                raise WriteRefused('old-file-changed', 'The existing .meedyameta file changed while it was being read. Nothing was changed.')
            # Only the base64 alphabet and padding may be copied.
            if piece.translate(None, b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/='):
                # A damaged item must not be copied into a new file.
                raise WriteRefused('damaged-item', 'An item in the existing .meedyameta file is damaged, so the file was not rewritten. Nothing was changed.')
            # Write it.
            out.write(piece)
            # Count down.
            left -= len(piece)
    # Close the data string and the record.
    out.write(b'"\n    }')


def _compose(doc_top, entries_bytes, pool, out):
    """Write the whole manifest to `out`: the top-level members in order (the entries from `entries_bytes`), then `assets` last.

    `doc_top` is an ordered dict of the top-level members except `entries` and `assets`, with the marker value None at
    the place where `entries` goes. `entries_bytes` is a list of byte strings, one per entry. `pool` is a list of
    (key, record, source) for the assets."""
    # The opening brace.
    out.write(b'{\n')
    # Each top-level member, comma separated.
    first = True
    # Walk the members.
    for name, value in doc_top.items():
        # A comma before every member but the first.
        out.write(b'' if first else b',\n')
        # Now not first.
        first = False
        # The name.
        out.write(b'  ' + json.dumps(name, ensure_ascii=False).encode('utf-8') + b': ')
        # The entries: an array of raw pieces.
        if name == 'entries':
            # Open the array.
            out.write(b'[\n')
            # Each entry, indented at level 2, separated by commas.
            for index, piece in enumerate(entries_bytes):
                # Separator.
                out.write(b'' if index == 0 else b',\n')
                # Two spaces more than the array.
                out.write(b'    ' + piece)
            # Close the array.
            out.write(b'\n  ]')
        # Everything else.
        else:
            # The value, nested at level 1.
            out.write(_dump(value, 1))
    # The assets last (spec 17.6).
    if pool:
        # A comma after the last member.
        out.write(b',\n  "assets": {\n')
        # Each asset.
        for index, (key, record, source) in enumerate(pool):
            # Separator.
            out.write(b'' if index == 0 else b',\n')
            # The member.
            _write_asset(out, key, record, source)
        # Close assets.
        out.write(b'\n  }')
    # Close the document, with a final newline.
    out.write(b'\n}\n')


# ----------------------------------------------------------------------------------------------- the public call
def write_entry(folder, media_file_name, identity, content, new_assets=None, *, old_identity=None, limits=reader.DEFAULT_LIMITS,
                generator=None, extension=None, now=None, attempts=ATTEMPTS):
    """Write or update the entry for one media file in the manifest beside it.

    folder: the media file's folder (the manifest is written there and nowhere else).
    media_file_name: the saved media file's name (the manifest name follows from it, spec 4.1).
    identity: the `media` block (see make_identity). old_identity: the block the media file had BEFORE this job changed it,
        used to find the entry to replace (spec 6.4).
    content: dict with optional lists tags, editions, pictures, attachments, losses (and omitted), written to the entry.
    new_assets: dict of key to NewAsset for the binary items the content refers to.
    limits: the writer's size limits (reader.Limits); never above the ceilings. generator: {'app', 'version', 'build'}.
    extension: this app's own per-entry data, stored under its extension key. now: a datetime for tests.

    Returns a WriteResult. Raises WriteRefused when nothing was written (in plain words, ending "Nothing was changed.").
    A failure leaves no temporary file behind and never touches a file it did not create, except the one atomic replace."""
    # The manifest name and place.
    destination = Path(folder) / reader.manifest_name(media_file_name)
    # The caller's assets.
    new_assets = dict(new_assets or {})
    # The generator block: an app name at least; never a path or account.
    generator = dict(generator or {'app': 'MeedyaMuxer'})
    # Try again when the file changes under us (spec 17.5).
    last = None
    # Bounded retries.
    for _ in range(max(1, attempts)):
        # One try.
        try:
            # Do the work.
            return _attempt(destination, identity, old_identity, content, new_assets, limits, generator, extension, now)
        # The old file changed between reading and replacing: read it again.
        except _Changed as changed:
            # Remember why.
            last = changed
    # Still changing: stop and say so.
    raise WriteRefused('changed-meanwhile', 'The .meedyameta file was changed by another program while it was being updated, so it was left as it is. Nothing was changed.') from last


def preflight(folder, media_file_name, identity, old_identity=None):
    """Say, before anything irreversible is done, whether write_entry could write now. Returns None when it could, or a plain sentence saying why not.

    It opens the manifest beside the media file the same way write_entry does (an unreadable file, a newer version, two entries
    for one file, a 65th entry) and checks that the folder can be written to. It writes nothing. The answer can go stale (another
    program may change the file afterwards), so write_entry still checks again; this only stops a replace that is certain to lose data."""
    # The manifest's name and place.
    destination = Path(folder) / reader.manifest_name(media_file_name)
    # A folder that cannot be written to can never hold a manifest.
    if not os.path.isdir(folder) or not os.access(folder, os.W_OK | os.X_OK):
        # Plain words.
        return 'The folder cannot be written to, so the .meedyameta file cannot be kept there.'
    # No file yet: a new one can be made.
    if not os.path.lexists(destination):
        # Fine.
        return None
    # Open it as the writer does.
    try:
        # Never follows a link; nothing is written.
        old = reader.open_manifest(destination)
    # Not understood: the writer would refuse.
    except reader.MetaRefused as refused:
        # Say why in plain words.
        return f'The existing .meedyameta file cannot be changed. {refused.message}'
    # A file the person may not read or that vanished.
    except OSError as error:
        # A short note.
        return f'The existing .meedyameta file cannot be opened ({error.__class__.__name__}).'
    # Always release the file.
    with old:
        # A newer version or a section that must be understood.
        if old.read_only:
            # The writer would refuse.
            return reader.REASON_TEXT[old.read_only]
        # Look for the entry the writer would replace.
        for candidate in (old_identity, identity):
            # No identity to try.
            if candidate is None:
                # Skip.
                continue
            # Match it.
            match = old.match(candidate)
            # Two entries claim the file.
            if match.result == 'conflict':
                # The writer would refuse.
                return reader.REASON_TEXT['entries-conflict'] + ' Choose which one to keep first.'
            # Found one: it will be replaced, so there is room.
            if match.result == 'use':
                # Fine.
                return None
        # A new entry needs room (at most 64).
        if len(old.entries) >= 64:
            # The writer would refuse.
            return 'The .meedyameta file already holds 64 entries, so another cannot be added.'
    # Fine.
    return None


class _Changed(Exception):
    """Internal: the old manifest changed after it was read."""


def _attempt(destination, identity, old_identity, content, new_assets, limits, generator, extension, now):
    """One try of write_entry (see there)."""
    # Never above the ceilings, never below the floors.
    limits = reader.clamp_limits({name: getattr(limits, name) for name in reader.Limits.__slots__})
    # The folder must exist and the name must not be a link or a special file (reading it would refuse that anyway).
    old = None
    # Is there something at the name already (a link counts: lexists does not follow it)?
    if os.path.lexists(destination):
        # Read it strictly.
        try:
            # Opening never follows a link and never blocks.
            old = reader.open_manifest(destination)
        # Not readable: never overwrite what cannot be understood.
        except reader.MetaRefused as refused:
            # Say why in plain words.
            raise WriteRefused('unreadable', f'The existing .meedyameta file was not changed. {refused.message}') from None
    # Always release the old file.
    try:
        # A read-only file (newer version, mustUnderstand) is never written.
        if old is not None and old.read_only:
            # Refuse.
            raise WriteRefused(old.read_only, reader.REASON_TEXT[old.read_only] + ' Nothing was changed.')
        # Find the entry to replace.
        index = None
        # Only when there is an old file.
        if old is not None:
            # The entry that described the file before this job, then the one that describes it now.
            for candidate in (old_identity, identity):
                # No identity to try.
                if candidate is None:
                    # Skip.
                    continue
                # Match it.
                match = old.match(candidate)
                # Two entries claim it: ask the person, write nothing (spec 6.3).
                if match.result == 'conflict':
                    # Refuse.
                    raise WriteRefused('entries-conflict', reader.REASON_TEXT['entries-conflict'] + ' Choose which one to keep first. Nothing was changed.')
                # Found one.
                if match.result == 'use':
                    # Its place in the list.
                    index = next(i for i, e in enumerate(old.entries) if e is match.entry)
                    # Stop looking.
                    break
        # A new entry needs room (at most 64).
        if old is not None and index is None and len(old.entries) >= 64:
            # Refuse.
            raise WriteRefused('too-many', 'The .meedyameta file already holds 64 entries, so another cannot be added. Nothing was changed.')
        # The entry id: kept when updating, new when adding.
        entry_id = old.entries[index]['entryId'] if index is not None else secrets.token_hex(16)
        # Assets already in the file (they cost nothing to refer to).
        pool_keys = set(old.assets) if old is not None else set()
        # Apply the per-item limits.
        content = _apply_limits(content, new_assets, limits, pool_keys)
        # The time stamp.
        stamp = now_stamp(now)
        # The new entry.
        entry = _build_entry(identity, content, entry_id, generator, stamp, extension)
        # Carry unknown members from the entry it replaces.
        if index is not None:
            # Copy.
            _carry_entry(old.entries[index], entry)
        # The file-limit order (spec 17.7) is applied by choosing which new items to keep.
        entry = _fit_to_file_limit(old, index, entry, new_assets, limits)
        # The top-level members.
        top = _top_members(old, generator, stamp, extension)
        # The entry list, as byte strings: old entries are copied byte for byte, the new one is serialised.
        pieces = _entry_pieces(old, index, entry)
        # Which assets stay: every key that appears as a string anywhere outside `assets` (spec 13.4).
        referenced = _referenced_keys(top, old, index, entry, pieces)
        # The pool: old assets first (in their order), then new ones.
        pool = _pool(old, new_assets, referenced)
        # Write a temporary file in the same folder.
        temp = destination.with_name(f'.{destination.name}.{secrets.token_hex(8)}.part')
        # From here the temporary file must be removed on any failure.
        try:
            # Create it exclusively, not following a link.
            descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666)
            # A buffered file object for writing.
            with os.fdopen(descriptor, 'wb') as out:
                # Compose the document.
                _compose(top, pieces, pool, out)
                # Flush Python's buffer.
                out.flush()
                # And the drive's.
                _fsync(out.fileno())
            # The new file may not pass the writer's own limit.
            size = temp.stat().st_size
            # Over the limit: do not write.
            if size > limits.file:
                # Refuse.
                raise WriteRefused('file-limit', 'The .meedyameta file would be larger than the limit in Settings, so it was not written. Nothing was changed.')
            # Read it back with the strict reader and check every new item.
            _verify(temp, new_assets, pool)
            # Put it in place.
            if old is None:
                # A new manifest: never replaces anything.
                try:
                    # Publish by link or exclusive rename.
                    _publish(temp, destination)
                # Someone made one meanwhile: start again and read it.
                except FileExistsError:
                    # Retry.
                    raise _Changed() from None
            # A changed manifest.
            else:
                # Is the old file still the one that was read? (size and SHA-256, spec 17.5)
                _check_unchanged(destination, old)
                # Keep the old permissions.
                os.chmod(temp, stat.S_IMODE(os.stat(destination).st_mode))
                # One atomic replace.
                os.replace(temp, destination)
        # Always remove the temporary file if it is still there.
        finally:
            # It is gone after a successful rename; a link leaves it behind.
            try:
                # Remove only the file this call created.
                os.unlink(temp)
            # Already gone.
            except FileNotFoundError:
                # Fine.
                pass
        # Report.
        return WriteResult(path=str(destination), action='updated' if old is not None and index is not None else 'created' if old is None else 'added',
                           entry_id=entry_id, omitted=entry.get('omitted', []), size=size, assets=[key for key, _, _ in pool])
    # Release the old file.
    finally:
        # Close when open.
        if old is not None:
            # Release.
            old.close()


def _check_unchanged(destination, old):
    """Raise _Changed unless the file at `destination` is still the regular file whose size and SHA-256 were read."""
    # The file may have been replaced by a link or removed.
    try:
        # lstat does not follow a link.
        info = os.lstat(destination)
    # Gone.
    except OSError:
        # Changed.
        raise _Changed() from None
    # Not a regular file any more.
    if not stat.S_ISREG(info.st_mode) or info.st_size != old.size:
        # Changed.
        raise _Changed()
    # Hash the bytes again.
    digest = hashlib.sha256()
    # Open without following a link.
    descriptor = os.open(destination, os.O_RDONLY | os.O_NOFOLLOW)
    # Read in chunks.
    with os.fdopen(descriptor, 'rb') as file:
        # Loop.
        while True:
            # A chunk.
            piece = file.read(reader.CHUNK)
            # The end.
            if not piece:
                # Stop.
                break
            # Hash.
            digest.update(piece)
    # Different bytes.
    if digest.hexdigest() != old.sha256:
        # Changed.
        raise _Changed()


def _top_members(old, generator, stamp, extension):
    """The top-level members except `assets`, in order, with `entries` as a marker. The old file's unknown members and order are kept; `integrity` is dropped because its digest would be wrong."""
    # A new file: the order of spec 5.1.
    if old is None:
        # Build it.
        top = {'format': 'meedyameta', 'schemaVersion': '%d.%d' % OWN_VERSION, 'mustUnderstand': [], 'generator': generator,
               'written': stamp, 'entries': None}
        # The file-level extension, when this writer has one.
        if extension:
            # Our key.
            top['extensions'] = {OWN_EXTENSION: {'version': 1}}
        # Done.
        return top
    # An old file: keep its members in their order.
    top = {}
    # Walk the old members.
    for name, value in old.doc.items():
        # Assets are written last by the composer.
        if name == 'assets':
            # Skip.
            continue
        # The integrity digest would no longer match (spec 14.5 leaves it optional); it is dropped, and the omission is reported by the caller's notes.
        if name == 'integrity':
            # Skip.
            continue
        # The version never goes down.
        if name == 'schemaVersion':
            # Compare (major, minor).
            old_version = tuple(int(part) for part in value.split('.'))
            # The higher of the two.
            top[name] = '%d.%d' % max(old_version, OWN_VERSION)
        # The generator and time are this write's.
        elif name == 'generator':
            # Replace.
            top[name] = generator
        # The time.
        elif name == 'written':
            # Replace.
            top[name] = stamp
        # The entries go here.
        elif name == 'entries':
            # A marker.
            top[name] = None
        # Anything else is kept as it was read.
        else:
            # Copy.
            top[name] = value
    # The file-level extension: add this writer's key without touching others.
    if extension:
        # Existing extensions.
        exts = dict(top.get('extensions') or {})
        # Ours.
        exts.setdefault(OWN_EXTENSION, {'version': 1})
        # Store.
        top['extensions'] = exts
    # The members.
    return top


def _entry_pieces(old, index, entry):
    """The entries as byte strings: untouched old entries copied byte for byte from the old file, the new one serialised."""
    # The pieces.
    pieces = []
    # A new file: only the new entry.
    if old is None:
        # One entry.
        return [_dump(entry, 2)]
    # Walk the old entries by their saved offsets.
    for position, (start, end) in enumerate(old.entry_spans):
        # The entry being replaced.
        if position == index:
            # Serialise the new one in its place.
            pieces.append(_dump(entry, 2))
        # An untouched entry: raw bytes.
        else:
            # Read them from the old file.
            old._file.seek(start)
            # Exactly the bytes between the braces.
            raw = old._file.read(end - start)
            # They must be all there.
            if len(raw) != end - start:
                # The old file shrank.
                raise _Changed()
            # Keep.
            pieces.append(raw)
    # A new entry goes at the end.
    if index is None:
        # Append.
        pieces.append(_dump(entry, 2))
    # The list.
    return pieces


def _referenced_keys(top, old, index, entry, pieces):
    """The asset keys that some string outside `assets` equals (spec 13.4): the top-level members and every entry's text."""
    # The parts to search, as parsed JSON: the top-level members, the new entry, and every old entry except the replaced one.
    parts = [v for v in top.values() if v is not None] + [entry]
    # The old entries are already parsed, so no raw text search is needed (that missed escaped forms and names).
    if old is not None:
        # Every other entry.
        parts.extend(e for position, e in enumerate(old.entries) if position != index)
    # The keys found.
    found = set()
    # Names and values of every string in those parts.
    for text in _strings(parts):
        # A key shape.
        if text.startswith('sha256:'):
            # Remember.
            found.add(text)
    # The set.
    return found


def _pool(old, new_assets, referenced):
    """[(key, record, source)] for every asset that stays: old ones that are referenced (in their order), then new ones that are referenced and not already there."""
    # The result.
    pool = []
    # Keys already placed.
    placed = set()
    # Old assets.
    if old is not None:
        # In their order.
        for key, record in old.assets.items():
            # Only when something still refers to it.
            if key in referenced:
                # The data is copied from the old file; an external record has none.
                data = record.get('data')
                # Add it.
                pool.append((key, record, (old, data) if isinstance(data, reader.DataRef) else None))
                # Remember.
                placed.add(key)
    # New assets, in the order given.
    for key, asset in new_assets.items():
        # Only referenced ones, and not twice.
        if key in referenced and key not in placed:
            # The record, with the claims the caller knows.
            record = {'type': asset.mime, 'bytes': asset.size}
            # Width, height, frames, durationNs in schema order.
            for name in ('width', 'height', 'frames', 'durationNs'):
                # Only the ones given.
                if asset.claims.get(name) is not None:
                    # Add.
                    record[name] = asset.claims[name]
            # The encoding marker; the data is written by the composer.
            record['encoding'] = 'base64'
            # Add.
            pool.append((key, record, asset))
            # Remember.
            placed.add(key)
    # The pool.
    return pool


def _fit_to_file_limit(old, index, entry, new_assets, limits):
    """Apply the whole-file limit (spec 17.7). Items are kept in this order: items the media file does not hold, then items it also holds, each in document order; those that do not fit are listed in `omitted` with reason `file-limit`."""
    # The cost of the pieces that must stay: other entries and the old pool entries they refer to.
    fixed = SLACK
    # Other entries are copied whole.
    if old is not None:
        # Their raw sizes.
        fixed += sum(end - start for position, (start, end) in enumerate(old.entry_spans) if position != index)
        # Old assets that other entries (or unknown members) still refer to stay.
        fixed += _old_pool_cost(old, index)
    # The entry with no new asset-bearing items at all.
    items = _item_groups(entry)
    # The metadata cost of the entry itself.
    fixed += len(_dump(entry, 2))
    # Budget left for new binary data.
    budget = limits.file - fixed
    # Assets already costed (in the old pool, or chosen).
    chosen = set(old.assets) if old is not None else set()
    # Which items to drop.
    drop = {'pictures': set(), 'attachments': set(), 'tags': set()}
    # Extra omitted records.
    extra = []
    # Group 0 first, then group 1, each in document order.
    for group, order, kind, position, keys in sorted(items, key=lambda item: (item[0], item[1])):
        # The cost of the keys not yet chosen.
        cost = sum(_bytes_of_base64(new_assets[key].size) + 400 for key in dict.fromkeys(keys) if key in new_assets and key not in chosen)
        # It fits.
        if cost <= budget:
            # Take it.
            budget -= cost
            # Its assets are now chosen.
            chosen.update(keys)
        # It does not.
        else:
            # Leave it out.
            drop[kind].add(position)
            # Say so.
            thing = entry[kind][position]
            # A record for the list.
            record = {'role': thing.get('role', 'tag'), 'reason': 'file-limit'}
            # Type and size, when known.
            asset = new_assets.get(keys[0])
            # Add them.
            if asset is not None:
                # Type.
                record['type'] = asset.mime
                # Size.
                record['bytes'] = asset.size
            # Add.
            extra.append(record)
    # Nothing to drop.
    if not extra:
        # The entry as it was.
        return entry
    # Rebuild the lists without the dropped items.
    result = dict(entry)
    # Pictures and attachments simply lose the entries.
    for kind in ('pictures', 'attachments'):
        # Only when present.
        if kind in result:
            # Keep the others.
            kept = [item for position, item in enumerate(result[kind]) if position not in drop[kind]]
            # Store or remove.
            if kept:
                # Store.
                result[kind] = kept
            # None left.
            else:
                # Remove the empty list.
                del result[kind]
    # Tags lose their binary values (or go when none are left).
    if 'tags' in result:
        # Rebuild.
        tags = []
        # Walk.
        for position, tag in enumerate(result['tags']):
            # Not dropped.
            if position not in drop['tags']:
                # Keep.
                tags.append(tag)
        # Store or remove.
        if tags:
            # Store.
            result['tags'] = tags
        # None left.
        else:
            # Remove.
            del result['tags']
    # The omitted list grows.
    result['omitted'] = list(result.get('omitted', [])) + extra
    # The entry.
    return result


def _old_pool_cost(old, index):
    """The base64 size of the old assets that something outside entry `index` still refers to (they stay in the file)."""
    # Keys referred to by other entries or unknown members.
    keep = set()
    # Other entries' parsed content: names and values (spec 13.4).
    for position, entry in enumerate(old.entries):
        # The replaced entry does not count.
        if position != index:
            # Which old keys appear.
            keep.update(text for text in _strings(entry) if text in old.assets)
    # Keys in unknown top-level members.
    for name, value in old.doc.items():
        # Skip the parts that are handled elsewhere.
        if name not in ('assets', 'entries', 'integrity'):
            # Strings.
            keep.update(text for text in _strings(value) if text in old.assets)
    # The cost.
    return sum(record_size(old.assets[key]) for key in keep)


def record_size(record):
    """Approximate size of an asset record on disk: its base64 text plus 400 bytes for the member itself."""
    # The data string length when known; the claimed bytes otherwise.
    data = record.get('data')
    # A reference.
    if isinstance(data, reader.DataRef):
        # Its length plus the record text.
        return data.length + 400
    # Without data (external).
    return 400


def _verify(temp, new_assets, pool):
    """Read the temporary file back strictly and check every new item in it. Raises WriteRefused when anything is wrong, so a file this writer could not read itself is never put in place."""
    # Read it with the ceilings (never the writer's own, so a written file is always readable by everyone).
    try:
        # Open and parse.
        manifest = reader.open_manifest(temp)
    # Our own output is not valid: a bug or bad input.
    except reader.MetaRefused as refused:
        # Report.
        raise WriteRefused('self-check', f'The new .meedyameta file did not pass its own check ({refused.reason}), so it was not written. Nothing was changed.') from None
    # Close the file at the end.
    with manifest:
        # Only new items need checking: old items were copied as they were and are checked by whoever reads them.
        for key, _, source in pool:
            # A new item.
            if isinstance(source, NewAsset):
                # Origins of the pictures that use it (for GIF and TIFF rules).
                origins = [origin for k, _, origin in manifest.references() if k == key]
                # Check it fully.
                try:
                    # Decode, hash, sniff.
                    manifest.check_asset(key, origins)
                # Refused.
                except reader.ItemRefused as refused:
                    # Do not write a file whose own item would be refused.
                    raise WriteRefused('self-check', f'An item did not pass its own check ({refused.reason}), so the .meedyameta file was not written. Nothing was changed.') from None
    # Fine.
    return True


# ----------------------------------------------------------------------------------------------- the chapter-analysis block
def set_analysis_block(folder, media_file_name, identity, block, *, can_replace=None, limits=reader.DEFAULT_LIMITS, generator=None,
                       now=None, attempts=ATTEMPTS):
    """Put the chapter-analysis block (spec 13.5) into the entry of one media file, changing nothing else.

    folder / media_file_name / identity: as for write_entry (the manifest beside the media file, and the file's `media` block).
    block: the sealed block text made by the bundled helper. can_replace: a function that is given the extension record already
    in the entry and says whether this version may replace it; a block this version cannot read, or one that is not about this
    file, must be kept (return False), and then nothing is written (reason 'block-kept').

    Only the one extension key `com.meedyasuite.analysis` of the entry for this file changes: every other entry is copied byte for byte,
    and inside this entry every member, other extension and unknown member is written back as it was read, in the same order
    (the entry's own `written` stays as it was, because its details did not change). The top-level `generator` and `written` are
    this write's, as for any write (spec 17.3).

    Raises WriteRefused when nothing was written: 'no-entry' (no manifest, or none of its entries is this file, so the caller makes
    the entry the usual way first), 'entries-conflict' (two entries claim the file), a read-only file, an unreadable file, 'block-kept',
    'file-limit' or 'changed-meanwhile'. Returns a WriteResult."""
    # The manifest's name and place.
    destination = Path(folder) / reader.manifest_name(media_file_name)
    # Try again when the file changes under us (spec 17.5).
    last = None
    # Bounded retries.
    for _ in range(max(1, attempts)):
        # One try.
        try:
            # Do the work.
            return _attempt_extension(destination, identity, reader.ANALYSIS_EXTENSION, {'version': 1, 'block': block}, can_replace, limits,
                                      dict(generator or {'app': 'MeedyaMuxer'}), now, 'block-kept', ANALYSIS_KEPT_TEXT)
        # The old file changed between reading and replacing: read it again.
        except _Changed as changed:
            # Remember why.
            last = changed
    # Still changing: stop and say so.
    raise WriteRefused('changed-meanwhile', 'The .meedyameta file was changed by another program while it was being updated, so it was left as it is. Nothing was changed.') from last


# The plain-English reason given when a chapter-analysis block this version cannot read is kept (set_analysis_block).
ANALYSIS_KEPT_TEXT = 'A summary this version cannot read is already kept in the entry, so it was left as it is. Nothing was changed.'
# The plain-English reason given when a display section this version cannot read is kept (set_display_section).
DISPLAY_KEPT_TEXT = 'A picture-area section this version cannot read is already kept in the entry, so it was left as it is. Nothing was changed.'


def _attempt_extension(destination, identity, key, record, can_replace, limits, generator, now, kept_reason, kept_text):
    """One try of changing exactly one extension key of one entry (set_analysis_block and set_display_section use it).

    key: the extension key to set. record: the whole record to put under it. can_replace: says whether a record already under the
    key may be replaced (None means never). kept_reason / kept_text: the reason code and plain words when it may not.
    After the temporary file is written and read back strictly, the record in it is compared with `record`; a difference raises
    WriteRefused('verify-failed') before anything is replaced."""
    # Never above the ceilings, never below the floors.
    limits = reader.clamp_limits({name: getattr(limits, name) for name in reader.Limits.__slots__})
    # There must be a manifest already: this call never creates one.
    if not os.path.lexists(destination):
        # The caller makes the entry the usual way first.
        raise WriteRefused('no-entry', 'There is no .meedyameta file for this media file yet. Nothing was changed.')
    # Read it strictly; a link or an odd file is refused.
    try:
        # Never follows a link.
        old = reader.open_manifest(destination)
    # Not readable: never overwrite what cannot be understood.
    except reader.MetaRefused as refused:
        # Plain words.
        raise WriteRefused('unreadable', f'The existing .meedyameta file was not changed. {refused.message}') from None
    # Always release the old file.
    try:
        # A read-only file (newer version, mustUnderstand) is never written.
        if old.read_only:
            # Refuse.
            raise WriteRefused(old.read_only, reader.REASON_TEXT[old.read_only] + ' Nothing was changed.')
        # The entry for this file, exactly as a reader chooses it.
        match = old.match(identity)
        # Two entries claim the file: ask the person, write nothing (spec 6.3).
        if match.result == 'conflict':
            # Refuse.
            raise WriteRefused('entries-conflict', reader.REASON_TEXT['entries-conflict'] + ' Choose which one to keep first. Nothing was changed.')
        # No entry for exactly this file (a stale or same-content entry is not this file's).
        if match.result != 'use':
            # The caller makes one first.
            raise WriteRefused('no-entry', 'The .meedyameta file has no entry for this version of the media file yet. Nothing was changed.')
        # Its place in the list.
        index = next(i for i, e in enumerate(old.entries) if e is match.entry)
        # A copy to change, so the parsed document stays as read.
        entry = copy.deepcopy(old.entries[index])
        # The extensions the entry has now.
        extensions = entry.get('extensions')
        # An extensions member that is not an object cannot be added to.
        if extensions is not None and not isinstance(extensions, dict):
            # Keep it.
            raise WriteRefused(kept_reason, 'The entry has an extensions member this version does not understand, so it was left as it is. Nothing was changed.')
        # A record already there: only replaced when the caller says this version may.
        existing = extensions.get(key) if extensions else None
        # Ask the caller.
        if existing is not None and (can_replace is None or not can_replace(existing)):
            # Keep it.
            raise WriteRefused(kept_reason, kept_text)
        # The new record under the key; a replaced key keeps its place among the extensions, a new one goes last.
        extensions = dict(extensions or {})
        # Set the one key.
        extensions[key] = record
        # Put them back (an entry that had none gets the member at its end, where spec 6.1 lists it).
        entry['extensions'] = extensions
        # The time stamp.
        stamp = now_stamp(now)
        # The top-level members: the old ones in order, this write's generator and time, no extension of ours at file level.
        top = _top_members(old, generator, stamp, None)
        # The entries as byte strings: every other entry is copied from the old file, this one is written again.
        pieces = _entry_pieces(old, index, entry)
        # Which assets stay.
        referenced = _referenced_keys(top, old, index, entry, pieces)
        # The old assets, in their order (this call adds none).
        pool = _pool(old, {}, referenced)
        # A temporary file in the same folder.
        temp = destination.with_name(f'.{destination.name}.{secrets.token_hex(8)}.part')
        # From here the temporary file must be removed on any failure.
        try:
            # Create it exclusively, not following a link.
            descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666)
            # A buffered file object for writing.
            with os.fdopen(descriptor, 'wb') as out:
                # Compose the document.
                _compose(top, pieces, pool, out)
                # Flush Python's buffer.
                out.flush()
                # And the drive's.
                _fsync(out.fileno())
            # The new file may not pass the writer's own limit.
            size = temp.stat().st_size
            # Over the limit: do not write.
            if size > limits.file:
                # Refuse.
                raise WriteRefused('file-limit', 'The .meedyameta file would be larger than the limit in Settings, so it was not written. Nothing was changed.')
            # Read it back with the strict reader before it is put in place.
            _verify(temp, {}, pool)
            # The record in the new file is exactly the one meant; if not, nothing is saved.
            _verify_extension(temp, entry['entryId'], key, record)
            # Is the old file still the one that was read? (size and SHA-256, spec 17.5)
            _check_unchanged(destination, old)
            # Keep the old permissions.
            os.chmod(temp, stat.S_IMODE(os.stat(destination).st_mode))
            # One atomic replace.
            os.replace(temp, destination)
        # Always remove the temporary file if it is still there.
        finally:
            # It is gone after a successful rename.
            try:
                # Remove only the file this call created.
                os.unlink(temp)
            # Already gone.
            except FileNotFoundError:
                # Fine.
                pass
        # Report.
        return WriteResult(path=str(destination), action='updated', entry_id=entry['entryId'], omitted=entry.get('omitted', []), size=size,
                           assets=[key for key, _, _ in pool])
    # Release the old file.
    finally:
        # Close it.
        old.close()


def _verify_extension(temp, entry_id, key, record):
    """Read the temporary file back strictly and check that the entry `entry_id` holds exactly `record` under `key`.

    Raises WriteRefused('verify-failed') when the entry is missing or the record differs, so nothing is replaced."""
    # Open it the way every reader will.
    try:
        # Parse strictly.
        manifest = reader.open_manifest(temp)
    # Not readable: report as a failed check.
    except reader.MetaRefused as refused:
        # Plain words.
        raise WriteRefused('verify-failed', f'The new .meedyameta file could not be read back ({refused.reason}), so it was not written. Nothing was changed.') from None
    # Always close it.
    with manifest:
        # The entry that was written.
        found = next((e for e in manifest.entries if isinstance(e, dict) and e.get('entryId') == entry_id), None)
        # Its extensions.
        extensions = found.get('extensions') if found else None
        # Compare with what was meant.
        if not isinstance(extensions, dict) or extensions.get(key) != record:
            # Differs: keep nothing.
            raise WriteRefused('verify-failed', 'The saved note did not match what was meant when it was read back, so it was not written. Nothing was changed.')
    # Fine.
    return True


def set_display_section(folder, media_file_name, identity, record, *, can_replace=None, limits=reader.DEFAULT_LIMITS, generator=None,
                        now=None, attempts=ATTEMPTS):
    """Put the display section (spec 13.6) into the entry of one media file, changing nothing else.

    As set_analysis_block, but the key is `com.meedyasuite.display` and `record` is the whole readable record (see display_section.make).
    A record this version cannot read is kept: WriteRefused('display-kept'). After writing, the record is read back and compared
    with `record`; a difference raises WriteRefused('verify-failed') and the old file stays as it was.
    Other refusals and the result are as for set_analysis_block."""
    # The manifest's name and place.
    destination = Path(folder) / reader.manifest_name(media_file_name)
    # Try again when the file changes under us (spec 17.5).
    last = None
    # Bounded retries.
    for _ in range(max(1, attempts)):
        # One try.
        try:
            # Do the work.
            return _attempt_extension(destination, identity, reader.DISPLAY_EXTENSION, record, can_replace, limits,
                                      dict(generator or {'app': 'MeedyaMuxer'}), now, 'display-kept', DISPLAY_KEPT_TEXT)
        # The old file changed between reading and replacing: read it again.
        except _Changed as changed:
            # Remember why.
            last = changed
    # Still changing: stop and say so.
    raise WriteRefused('changed-meanwhile', 'The .meedyameta file was changed by another program while it was being updated, so it was left as it is. Nothing was changed.') from last
