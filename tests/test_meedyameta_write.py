# The .meedyameta writer: one entry per media file, unknown members kept, assets kept or removed correctly, atomic, never overwrites what it cannot read (#408).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. No tool and no network. HOME and TMPDIR should be scratch folders when this runs."""
# copy makes independent copies of parsed documents.
import copy
# json reads and writes the documents.
import json
# os lists folders and makes links.
import os
# Path builds paths.
from pathlib import Path
# shutil removes scratch folders.
import shutil
# sys.path lets the test import the worker modules.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the framework.
import unittest
# mock lets one test change the file between the read and the replace.
from unittest import mock

# The worker modules live in src/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The reader and the writer under test.
import meedyameta as reader
import meedyameta_write as writer

# The vector folder.
VECTORS = Path(__file__).resolve().parents[1] / 'tests' / 'vectors' / 'meedyameta'
# The small pictures the vectors were made from.
JPEG = (VECTORS / 'assets' / 'chapter-16x16.jpg').read_bytes()
# A second, different picture.
JPEG2 = (VECTORS / 'assets' / 'cover-square-16x16.jpg').read_bytes()


# Test helper: builds the media-identity record a manifest entry needs (file name, container, size,
# duration, fingerprint) with defaults for a 1000-byte Clip.mkv. Returns the record.
def identity(name='Clip.mkv', size=1000, value='1' * 64, container='matroska', duration=5_000_000_000):
    """A media identity for the tests."""
    # Build the block.
    return writer.make_identity(name, container, size, duration, value)


# Test helper: opens a manifest, returns a deep copy of its entries, and closes it. A copy is needed
# because the manifest's data is not valid after the file is closed.
def entries_of(path):
    """The list of entries of a manifest on disk, read strictly."""
    # Read it.
    with reader.open_manifest(path) as manifest:
        # A copy that outlives the file.
        return copy.deepcopy(manifest.entries)


# Protects the .meedyameta writer (meedyameta_writer): creating a manifest, adding and updating
# entries without disturbing others, preserving unknown data from newer minor versions, dropping
# unused pictures safely, enforcing size and entry limits, and never overwriting or following
# files it must not touch. Failure means a user's saved pictures or another program's data in the
# manifest could be lost, corrupted or written to the wrong place.
class WriterTests(unittest.TestCase):
    """Each test works in its own scratch folder."""

    # Make a private scratch folder for each test and register its removal.
    def setUp(self):
        # A fresh folder.
        self.folder = Path(tempfile.mkdtemp(prefix='mm-write-'))
        # Removed afterwards.
        self.addCleanup(shutil.rmtree, self.folder, True)

    # Helper: sorted names of the files now in the scratch folder, to prove nothing extra was left or written.
    def names(self):
        # Every name in the folder, so a left-over temporary file would show.
        return sorted(p.name for p in self.folder.iterdir())

    # Scenario: first write for Clip.mkv with a tag, a chapter, a kept picture and a loss note.
    # Failure means a content type is dropped, the file is invalid, a local path leaks into it, or
    # the assets do not come after the entries.
    def test_a_new_manifest_holds_the_entry_pictures_and_chapters(self):
        # One picture, kept as the only copy of a chapter picture.
        asset = writer.NewAsset.from_bytes(JPEG, 'image/jpeg', width=16, height=16, frames=1)
        # The content.
        content = {'tags': [{'scope': {'kind': 'file'}, 'name': 'TITLE', 'values': [{'text': 'Live'}], 'inMedia': True}],
                   'editions': [{'uid': None, 'chapters': [{'uid': '5', 'start': 0, 'end': None, 'names': [{'name': 'One', 'language': 'en'}]}]}],
                   'pictures': [{'role': 'chapter', 'chapter': {'uid': '5'}, 'asset': asset.key, 'origin': 'kept', 'inMedia': False}],
                   'losses': [{'kind': 'chapter-pictures', 'detail': 'Picture of chapter 1', 'asset': asset.key, 'chapter': {'uid': '5'}}]}
        # Write it.
        result = writer.write_entry(self.folder, 'Clip.mkv', identity(), content, {asset.key: asset})
        # Created, with the right name and nothing else in the folder.
        self.assertEqual((result.action, self.names()), ('created', ['Clip.meedyameta']))
        # Read it back: the picture is byte for byte what went in.
        with reader.open_manifest(self.folder / 'Clip.meedyameta') as manifest:
            # No item problem.
            self.assertEqual(manifest.item_report(), [])
            # The same bytes.
            self.assertEqual(manifest.read_asset(asset.key), JPEG)
            # The chapter survived.
            self.assertEqual(manifest.entries[0]['editions'][0]['chapters'][0]['uid'], '5')
        # No path and no folder name anywhere in the file.
        text = (self.folder / 'Clip.meedyameta').read_text(encoding='utf-8')
        # Neither the scratch folder nor the user's home appear.
        self.assertNotIn(str(self.folder), text)
        # The file is plain JSON with assets last.
        self.assertLess(text.index('"entries"'), text.index('"assets"'))

    # Scenario: a second media file (the MP4) joins an existing manifest. Failure means the first
    # entry's exact text changes or the entry count is wrong.
    def test_a_second_media_file_adds_an_entry_and_changes_nothing_else_byte_for_byte(self):
        # The first file's entry.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {'tags': [{'scope': {'kind': 'file'}, 'name': 'TITLE', 'values': [{'text': 'MKV'}]}]})
        # Remember the exact bytes of the first entry.
        with reader.open_manifest(self.folder / 'Concert.meedyameta') as manifest:
            # Its raw text.
            first = Path(manifest.path).read_bytes()[manifest.entry_spans[0][0]:manifest.entry_spans[0][1]]
        # The MP4's entry.
        result = writer.write_entry(self.folder, 'Concert.mp4', identity('Concert.mp4', 20, 'b' * 64, 'mp4'), {'tags': [{'scope': {'kind': 'file'}, 'name': 'TITLE', 'values': [{'text': 'MP4'}]}]})
        # An added entry.
        self.assertEqual(result.action, 'added')
        # Two entries; the first one is byte for byte as before.
        raw = (self.folder / 'Concert.meedyameta').read_bytes()
        # The old bytes appear unchanged.
        self.assertIn(first, raw)
        # Two entries.
        self.assertEqual(len(entries_of(self.folder / 'Concert.meedyameta')), 2)

    # Scenario: re-write the MKV entry after the file changed (old identity supplied). Failure means
    # the entry gets a new id, or the other entry is touched.
    def test_updating_one_entry_keeps_its_id_and_leaves_the_other_alone(self):
        # Two entries.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {})
        # The second.
        writer.write_entry(self.folder, 'Concert.mp4', identity('Concert.mp4', 20, 'b' * 64, 'mp4'), {})
        # Their ids.
        before = [e['entryId'] for e in entries_of(self.folder / 'Concert.meedyameta')]
        # The MKV is saved again with a new size (so it is a different file now); the writer knows its old identity.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 11, 'c' * 64), {}, old_identity=identity('Concert.mkv', 10, 'a' * 64))
        # After: still two entries, same ids in the same order.
        after = entries_of(self.folder / 'Concert.meedyameta')
        # Ids kept.
        self.assertEqual([e['entryId'] for e in after], before)
        # The MKV entry now describes the new size.
        self.assertEqual(after[0]['media']['sizeBytes'], 11)
        # The MP4 entry is untouched.
        self.assertEqual(after[1]['media']['sizeBytes'], 20)

    # Scenario: a file from a newer minor version with extra members is rewritten by this version.
    # Failure means unknown fields are dropped, which would damage data owned by a newer app.
    def test_every_unknown_member_of_a_future_minor_version_survives_a_rewrite(self):
        # Copy the 1.3 vector into the folder under the name of its media file.
        target = self.folder / 'Concert.meedyameta'
        # Copy.
        target.write_bytes((VECTORS / 'valid' / 'v04-future-minor.meedyameta').read_bytes())
        # The old entry as a plain document.
        old = entries_of(target)[0]
        # Content made from the old entry with every unknown member stripped.
        content = {}
        # Sections.
        for section, kind in (('tags', 'tag'), ('pictures', 'picture'), ('attachments', 'attachment')):
            # Only the known members.
            content[section] = [{k: v for k, v in item.items() if k in writer._known(kind)} for item in old.get(section, ())]
        # Editions and chapters, stripped the same way (recursively).
        # Recursive helper: keep only the chapter fields this version knows, including children.
        def strip_chapter(chapter):
            # Known members only, children stripped too.
            kept = {k: v for k, v in chapter.items() if k in writer._known('chapter')}
            # Children.
            if 'children' in kept:
                # Recurse.
                kept['children'] = [strip_chapter(c) for c in kept['children']]
            # Done.
            return kept
        # Editions.
        content['editions'] = [dict({k: v for k, v in e.items() if k in writer._known('edition')}, chapters=[strip_chapter(c) for c in e['chapters']]) for e in old['editions']]
        # Losses and the omitted list.
        content['losses'] = old.get('losses', [])
        # The omitted list is a known member too.
        content['omitted'] = old.get('omitted', [])
        # The media block without its unknown members.
        media = {k: v for k, v in old['media'].items() if k in writer._known('media')}
        # Write over the same file: the media is the same file, so its entry is replaced.
        writer.write_entry(self.folder, 'Concert.mkv', media, content, generator={'app': 'MeedyaMuxer'})
        # Read both again.
        new = entries_of(target)[0]
        # An empty `omitted` list is not written (it says nothing).
        if old.get('omitted') == []:
            # Remove it from the old side.
            old.pop('omitted')
        # Apart from the writer's own stamps the entry is exactly what it was.
        for stamp in ('generator', 'written'):
            # Remove from both.
            old.pop(stamp)
            # And the new.
            new.pop(stamp)
        # Show a full diff on failure.
        self.maxDiff = None
        # Equal, including every unknown member (futureMember, the unknown picture role, extensions of other apps).
        self.assertEqual(new, old)
        # The top level keeps its unknown section and does NOT lower the version.
        with reader.open_manifest(target) as manifest:
            # Version 1.3 stays.
            self.assertEqual(manifest.doc['schemaVersion'], '1.3')
            # The unknown top-level section stays.
            self.assertEqual(manifest.doc['futureTopLevel'], {'any': ['thing', 1, True, None]})
            # Every asset the entry still uses is still there and checks out.
            self.assertEqual(manifest.item_report(), [])

    # Scenario: two pictures, one used by both entries and one only by the first, which is then rewritten
    # without it. Failure means unused data piles up, or a picture still used elsewhere is deleted.
    def test_an_asset_nothing_refers_to_any_more_is_removed_but_a_shared_one_stays(self):
        # Two entries sharing one picture; the MKV also has a private one.
        shared = writer.NewAsset.from_bytes(JPEG, 'image/jpeg', width=16, height=16, frames=1)
        # The private one.
        private = writer.NewAsset.from_bytes(JPEG2, 'image/jpeg', width=16, height=16, frames=1)
        # MKV entry.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64),
                           {'pictures': [{'role': 'cover-front', 'asset': shared.key}, {'role': 'logo', 'asset': private.key}]},
                           {shared.key: shared, private.key: private})
        # MP4 entry uses the shared picture too.
        writer.write_entry(self.folder, 'Concert.mp4', identity('Concert.mp4', 20, 'b' * 64, 'mp4'), {'pictures': [{'role': 'cover-front', 'asset': shared.key}]}, {shared.key: shared})
        # Now the MKV entry drops its logo.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {'pictures': [{'role': 'cover-front', 'asset': shared.key}]}, {shared.key: shared})
        # Read.
        with reader.open_manifest(self.folder / 'Concert.meedyameta') as manifest:
            # Only the shared picture is left.
            self.assertEqual(list(manifest.assets), [shared.key])
            # And it is stored once and still correct.
            self.assertEqual(manifest.item_report(), [])

    # Helper: writes Clip.mkv with one kept chapter picture. Returns (asset key, manifest path).
    def kept_picture_manifest(self):
        # One picture used by the MKV entry only.
        asset = writer.NewAsset.from_bytes(JPEG, 'image/jpeg', width=16, height=16, frames=1)
        # The entry that holds it.
        writer.write_entry(self.folder, 'Clip.mkv', identity(), {'pictures': [{'role': 'chapter', 'chapter': {'uid': '5'}, 'asset': asset.key, 'origin': 'kept', 'inMedia': False}]}, {asset.key: asset})
        # The key and the manifest's path.
        return asset.key, self.folder / 'Clip.meedyameta'

    # Helper: rewrites the Clip.mkv entry with only a tag, so its picture is no longer referenced.
    def rewrite_without_pictures(self):
        # The person removed the pictures: the same file, an entry with none.
        writer.write_entry(self.folder, 'Clip.mkv', identity(), {'tags': [{'scope': {'kind': 'file'}, 'name': 'TITLE', 'values': [{'text': 'x'}]}]}, {})

    # Scenario: another program's top-level extension mentions the picture key only as a JSON member
    # name. Failure means that program's data is cut off from its picture.
    def test_an_asset_named_only_as_a_member_name_in_a_top_level_extension_is_kept(self):
        # A manifest with one picture.
        key, path = self.kept_picture_manifest()
        # Another program stores something under the key as a NAME, outside every entry.
        doc = json.loads(path.read_text())
        doc['extensions'] = {'com.other.app': {'version': 1, 'thumbs': {key: {'note': 'x'}}}}
        path.write_text(json.dumps(doc, indent=2))
        # Our entry stops using the picture.
        self.rewrite_without_pictures()
        # The picture stays, because the other program's data names it.
        with reader.open_manifest(path) as manifest:
            self.assertEqual(list(manifest.assets), [key])

    # Scenario: same, but the mention is inside the entry being replaced. Failure means the picture is
    # deleted from under another program's extension.
    def test_an_asset_named_only_as_a_member_name_inside_the_replaced_entry_is_kept(self):
        # A manifest with one picture.
        key, path = self.kept_picture_manifest()
        # Another program stores something under the key as a name inside this entry's own extensions.
        doc = json.loads(path.read_text())
        doc['entries'][0]['extensions'] = {'com.other.app': {'version': 1, 'byDigest': {key: 1}}}
        path.write_text(json.dumps(doc, indent=2))
        # Our entry stops using the picture; the other program's members are carried over.
        self.rewrite_without_pictures()
        # The picture stays.
        with reader.open_manifest(path) as manifest:
            self.assertEqual(list(manifest.assets), [key])

    # Scenario: same, but the mention is in a different entry. Failure means other entries lose pictures.
    def test_an_asset_named_only_as_a_member_name_in_another_entry_is_kept(self):
        # A manifest with one picture.
        key, path = self.kept_picture_manifest()
        # A second entry whose extensions name the key.
        writer.write_entry(self.folder, 'Clip.mp4', identity('Clip.mp4', 20, 'b' * 64, 'mp4'), {})
        doc = json.loads(path.read_text())
        doc['entries'][1]['extensions'] = {'com.other.app': {'version': 1, 'byDigest': {key: 1}}}
        path.write_text(json.dumps(doc, indent=2))
        # The first entry stops using the picture.
        self.rewrite_without_pictures()
        # The picture stays.
        with reader.open_manifest(path) as manifest:
            self.assertEqual(list(manifest.assets), [key])

    # Scenario: another entry names the picture with a JSON escape (\u0073 for 's'). Failure means the
    # writer's text search misses escaped references and deletes a picture still in use.
    def test_an_asset_another_entry_refers_to_with_json_escapes_is_kept(self):
        # A manifest with one picture, shared by a second entry.
        key, path = self.kept_picture_manifest()
        # The second entry uses the picture too.
        asset = writer.NewAsset.from_bytes(JPEG, 'image/jpeg', width=16, height=16, frames=1)
        writer.write_entry(self.folder, 'Clip.mp4', identity('Clip.mp4', 20, 'b' * 64, 'mp4'), {'pictures': [{'role': 'cover-front', 'asset': key}]}, {key: asset})
        # Another program wrote the second reference with an escaped letter ("\u0073" is "s"): same string to any JSON parser.
        text = path.read_text()
        # The second reference to the key (the first is in the MKV entry).
        first = text.index('"asset": "sha256:')
        second = text.index('"asset": "sha256:', first + 1)
        # Escape it.
        text = text[:second] + '"asset": "\\u0073ha256:' + text[second + len('"asset": "sha256:'):]
        path.write_text(text)
        # The reader sees the same key.
        with reader.open_manifest(path) as manifest:
            self.assertEqual(manifest.entries[1]['pictures'][0]['asset'], key)
        # The first entry stops using the picture.
        self.rewrite_without_pictures()
        # The picture stays and the file reads without problems.
        with reader.open_manifest(path) as manifest:
            self.assertEqual((list(manifest.assets), manifest.item_report()), ([key], []))

    # Scenario: a 2 MiB picture with a 1 MiB limit. Failure means oversized items are written, or
    # they vanish without a record in the omitted list.
    def test_an_item_over_the_writers_limit_is_listed_in_omitted(self):
        # A 2 MiB "picture" of zeros behind a JPEG signature, with a 1 MiB limit.
        big = writer.NewAsset.from_bytes(b'\xff\xd8\xff\xe0' + bytes(2 * 1024 * 1024), 'image/jpeg')
        # Small enough picture.
        small = writer.NewAsset.from_bytes(JPEG, 'image/jpeg', width=16, height=16, frames=1)
        # Limits: still pictures at most 1 MiB.
        limits = reader.clamp_limits({'still': 1024 * 1024})
        # Write.
        result = writer.write_entry(self.folder, 'Clip.mkv', identity(), {'pictures': [{'role': 'cover-front', 'asset': big.key}, {'role': 'logo', 'asset': small.key}]},
                                    {big.key: big, small.key: small}, limits=limits)
        # One omitted record.
        self.assertEqual([(o['role'], o['reason']) for o in result.omitted], [('cover-front', 'item-too-large')])
        # The small picture was kept, the big one is not in the file.
        with reader.open_manifest(self.folder / 'Clip.meedyameta') as manifest:
            # Pool.
            self.assertEqual(list(manifest.assets), [small.key])
            # The entry lists the omission.
            self.assertEqual(manifest.entries[0]['omitted'][0]['bytes'], len(b'\xff\xd8\xff\xe0') + 2 * 1024 * 1024)

    # Scenario: a program binary and a file that claims to be a JPEG but is not. Failure means a
    # disallowed or mislabelled type is stored in the manifest.
    def test_a_type_that_is_not_allowed_is_never_written(self):
        # A program file claimed as a program type.
        odd = writer.NewAsset.from_bytes(b'\xcf\xfa\xed\xfe' + bytes(60), 'application/x-mach-binary')
        # And a JPEG claim for bytes that are not a JPEG.
        fake = writer.NewAsset.from_bytes(b'not a picture at all', 'image/jpeg')
        # Write.
        result = writer.write_entry(self.folder, 'Clip.mkv', identity(), {'attachments': [{'role': 'other', 'asset': odd.key}, {'role': 'other', 'asset': fake.key}]},
                                    {odd.key: odd, fake.key: fake})
        # Both are listed as omitted for their type.
        self.assertEqual([o['reason'] for o in result.omitted], ['type-not-allowed', 'type-not-allowed'])
        # And the file holds no assets.
        self.assertNotIn('assets', json.loads((self.folder / 'Clip.meedyameta').read_text(encoding='utf-8')))

    # Scenario: three 7 MiB pictures with a 16 MiB file limit; one is not held in the media, so the
    # manifest holds the only copy. Failure means the only copy is dropped instead of copies that
    # are also in the media file.
    def test_the_whole_file_limit_keeps_the_only_copies_first(self):
        # Two 3 MiB items: one the media also holds, one it does not; room for one of them with a 16 MiB floor, so use several.
        held = writer.NewAsset.from_bytes(JPEG + bytes([1]) * (7 * 1024 * 1024), 'image/jpeg')
        # The only copy.
        only = writer.NewAsset.from_bytes(JPEG + bytes([2]) * (7 * 1024 * 1024), 'image/jpeg')
        # A third.
        third = writer.NewAsset.from_bytes(JPEG + bytes([3]) * (7 * 1024 * 1024), 'image/jpeg')
        # Limits: still 8 MiB each, whole file 16 MiB (the lowest allowed): base64 of 7 MiB is 9.3 MiB, so only one fits.
        limits = reader.clamp_limits({'still': 8 * 1024 * 1024, 'file': 16 * 1024 * 1024})
        # Pictures: the held one listed first.
        pictures = [{'role': 'cover-front', 'asset': held.key, 'inMedia': True}, {'role': 'logo', 'asset': only.key, 'inMedia': False},
                    {'role': 'fanart', 'asset': third.key, 'inMedia': True}]
        # Write.
        result = writer.write_entry(self.folder, 'Clip.mkv', identity(), {'pictures': pictures}, {a.key: a for a in (held, only, third)}, limits=limits)
        # The only copy was kept; the two the media also holds were left out for the file limit.
        with reader.open_manifest(self.folder / 'Clip.meedyameta') as manifest:
            # Kept pictures.
            self.assertEqual([p['role'] for p in manifest.entries[0]['pictures']], ['logo'])
        # Omitted for the file limit.
        self.assertEqual(sorted((o['role'], o['reason']) for o in result.omitted), [('cover-front', 'file-limit'), ('fanart', 'file-limit')])
        # And the file is within the limit.
        self.assertLessEqual((self.folder / 'Clip.meedyameta').stat().st_size, limits.file)

    # Scenario: an unreadable file is at the manifest name. Failure means it is replaced, losing
    # whatever it was.
    def test_it_never_overwrites_a_file_it_cannot_read(self):
        # A manifest that is not valid JSON.
        target = self.folder / 'Clip.meedyameta'
        # Write nonsense.
        target.write_bytes(b'this is not a manifest')
        # Writing is refused.
        with self.assertRaises(writer.WriteRefused) as caught:
            # Try.
            writer.write_entry(self.folder, 'Clip.mkv', identity(), {})
        # In plain words, saying nothing was changed.
        self.assertIn('Nothing was changed', caught.exception.message)
        # The file is untouched and nothing else is left in the folder.
        self.assertEqual((target.read_bytes(), self.names()), (b'this is not a manifest', ['Clip.meedyameta']))

    # Scenario: manifests from a newer major version or needing unsupported features. Failure means
    # the writer alters files this version cannot fully understand.
    def test_read_only_files_are_never_written(self):
        # A newer major version and a mustUnderstand file.
        for vector in ('v06-newer-major', 'v07-must-understand'):
            # One sub-test each.
            with self.subTest(vector):
                # Copy it in.
                target = self.folder / 'Film.meedyameta'
                # The bytes.
                original = (VECTORS / 'valid' / f'{vector}.meedyameta').read_bytes()
                # Copy.
                target.write_bytes(original)
                # Refused.
                with self.assertRaises(writer.WriteRefused):
                    # Try.
                    writer.write_entry(self.folder, 'Film.mkv', identity('Film.mkv'), {})
                # Unchanged.
                self.assertEqual(target.read_bytes(), original)

    # Scenario: two entries describe the same media file. Failure means the writer guesses which
    # to change instead of stopping with a conflict reason.
    def test_two_entries_for_one_file_stop_the_write(self):
        # v03 with the MKV entry repeated.
        document = json.loads((VECTORS / 'valid' / 'v03-two-entries.meedyameta').read_text(encoding='utf-8'))
        # Repeat it.
        twin = copy.deepcopy(document['entries'][0])
        # New id.
        twin['entryId'] = 'e' * 32
        # Add.
        document['entries'].append(twin)
        # Write the manifest.
        target = self.folder / 'Concert.meedyameta'
        # Save.
        target.write_text(json.dumps(document), encoding='utf-8')
        # The media identity of the MKV entry.
        media = document['entries'][0]['media']
        # Refused.
        with self.assertRaises(writer.WriteRefused) as caught:
            # Try.
            writer.write_entry(self.folder, 'Concert.mkv', {k: media[k] for k in ('fileName', 'container', 'sizeBytes', 'durationNs', 'fingerprint')}, {})
        # For the conflict.
        self.assertEqual(caught.exception.reason, 'entries-conflict')

    # Scenario: preflight is asked about clean, conflicting and unreadable situations. Failure means
    # the user is not told why a write would fail, or preflight itself changes a file.
    def test_preflight_says_why_a_write_would_be_refused_and_writes_nothing(self):
        # No file yet: fine.
        self.assertIsNone(writer.preflight(self.folder, 'Clip.mkv', identity()))
        # Two entries for one file.
        document = json.loads((VECTORS / 'valid' / 'v03-two-entries.meedyameta').read_text(encoding='utf-8'))
        # The twin.
        twin = copy.deepcopy(document['entries'][0])
        # New id.
        twin['entryId'] = 'e' * 32
        # Add.
        document['entries'].append(twin)
        # Save.
        target = self.folder / 'Concert.meedyameta'
        # Write.
        target.write_text(json.dumps(document), encoding='utf-8')
        # The identity of the MKV entry.
        media = {k: document['entries'][0]['media'][k] for k in ('fileName', 'container', 'sizeBytes', 'durationNs', 'fingerprint')}
        # Remember the bytes.
        before = target.read_bytes()
        # A sentence, not an exception.
        self.assertIn('Choose which one to keep', writer.preflight(self.folder, 'Concert.mkv', media))
        # Not understood.
        target.write_bytes(b'not json')
        # A sentence again.
        self.assertIn('cannot be changed', writer.preflight(self.folder, 'Concert.mkv', media))
        # Nothing was written by either check.
        self.assertEqual(self.names(), ['Concert.meedyameta'])
        # And the first file was not touched.
        target.write_bytes(before)
        # Still the same.
        writer.preflight(self.folder, 'Concert.mkv', media)
        # Bytes unchanged.
        self.assertEqual(target.read_bytes(), before)

    # Scenario: a symbolic link sits at the manifest name. Failure means the write goes through the
    # link and alters another file.
    def test_a_link_at_the_manifest_name_is_never_written_through(self):
        # A link to some file.
        target = self.folder / 'elsewhere.txt'
        # The file.
        target.write_text('keep me')
        # The link under the manifest name.
        os.symlink(target, self.folder / 'Clip.meedyameta')
        # Refused.
        with self.assertRaises(writer.WriteRefused):
            # Try.
            writer.write_entry(self.folder, 'Clip.mkv', identity(), {})
        # The target is untouched.
        self.assertEqual(target.read_text(), 'keep me')

    # Scenario: another writer adds the MP4 entry just after this writer reads the file. Failure means
    # the other writer's entry is overwritten and lost.
    def test_a_change_by_someone_else_in_between_is_picked_up_and_never_lost(self):
        # An existing manifest with one entry.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {})
        # The real opener.
        real = reader.open_manifest
        # Count the opens.
        calls = {'count': 0}

        # Wrapper around open_manifest: the first time it opens the shared manifest it also lets a
        # 'someone else' add an entry.
        def opener(path, *args, **kwargs):
            # Open normally.
            manifest = real(path, *args, **kwargs)
            # After the first open of the real manifest, another program adds an entry for another file.
            if calls['count'] == 0 and Path(path).name == 'Concert.meedyameta':
                # Count it.
                calls['count'] += 1
                # The other program writes through the same writer (its own temp file and replace).
                writer.write_entry(self.folder, 'Concert.mp4', identity('Concert.mp4', 20, 'b' * 64, 'mp4'), {})
            # Return the (now stale) manifest.
            return manifest
        # Patch the opener the writer uses.
        with mock.patch.object(reader, 'open_manifest', opener):
            # Write the MKV entry again.
            writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {'tags': [{'scope': {'kind': 'file'}, 'name': 'TITLE', 'values': [{'text': 'new'}]}]})
        # Both the other program's entry and ours are in the file.
        names = [e['media']['fileName'] for e in entries_of(self.folder / 'Concert.meedyameta')]
        # Order kept.
        self.assertEqual(names, ['Concert.mkv', 'Concert.mp4'])
        # And our change is there.
        self.assertEqual(entries_of(self.folder / 'Concert.meedyameta')[0]['tags'][0]['values'][0]['text'], 'new')

    # Scenario: the manifest changes on every read. Failure means the writer loops, or writes over
    # a file in flux instead of stopping with 'changed-meanwhile'.
    def test_a_file_that_keeps_changing_is_left_alone_with_a_plain_message(self):
        # An existing manifest.
        writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {})
        # The real opener.
        real = reader.open_manifest
        # Someone appends whitespace after every open: the file changes each time.
        def opener(path, *args, **kwargs):
            # Open normally.
            manifest = real(path, *args, **kwargs)
            # Change the file after it was read.
            if Path(path).name == 'Concert.meedyameta':
                # Add a trailing space.
                with open(path, 'ab') as file:
                    # A harmless change that alters size and digest.
                    file.write(b' ')
            # Return it.
            return manifest
        # Patch.
        with mock.patch.object(reader, 'open_manifest', opener):
            # Refused after the bounded retries.
            with self.assertRaises(writer.WriteRefused) as caught:
                # Try.
                writer.write_entry(self.folder, 'Concert.mkv', identity('Concert.mkv', 10, 'a' * 64), {})
        # The reason.
        self.assertEqual(caught.exception.reason, 'changed-meanwhile')
        # No temporary file left.
        self.assertEqual(self.names(), ['Concert.meedyameta'])

    # Scenario: a picture file is rewritten after its fingerprint was taken. Failure means a manifest
    # is written whose stored data does not match its key.
    def test_a_source_that_changes_while_being_written_stops_the_write(self):
        # A picture file hashed once...
        path = self.folder / 'picture.jpg'
        # ...with its first content.
        path.write_bytes(JPEG)
        # The asset.
        asset = writer.NewAsset.from_file(path, 'image/jpeg', width=16, height=16, frames=1)
        # ...and then changed.
        path.write_bytes(JPEG2)
        # Writing is refused and leaves nothing behind.
        with self.assertRaises(writer.WriteRefused):
            # Try.
            writer.write_entry(self.folder, 'Clip.mkv', identity(), {'pictures': [{'role': 'cover-front', 'asset': asset.key}]}, {asset.key: asset})
        # Only the picture file is in the folder.
        self.assertEqual(self.names(), ['picture.jpg'])

    # Scenario: 64 entries exist and a 65th is added. Failure means the entry limit is not enforced.
    def test_the_sixty_fifth_entry_is_refused(self):
        # Sixty-four entries.
        for i in range(64):
            # One each.
            writer.write_entry(self.folder, 'Concert.mkv', identity('Concert%d.mkv' % i, i + 1, '%064x' % (i + 1)), {})
        # The 65th.
        with self.assertRaises(writer.WriteRefused) as caught:
            # Try.
            writer.write_entry(self.folder, 'Concert.mkv', identity('Concert64.mkv', 999, 'f' * 64), {})
        # The reason.
        self.assertEqual(caught.exception.reason, 'too-many')

    # Scenario: media names containing path parts or newlines. Failure means a name could point outside
    # the folder or break the file format.
    def test_a_path_in_the_media_name_is_refused_before_anything_is_written(self):
        # A folder path in the name.
        for bad in ('../x.mkv', '/etc/passwd', 'a\\b.mkv', 'a\nb.mkv', '..'):
            # One sub-test each.
            with self.subTest(bad):
                # Refused.
                with self.assertRaises(ValueError):
                    # Try.
                    writer.make_identity(bad, 'matroska', 1, 0, '0' * 64)
        # Nothing was written.
        self.assertEqual(self.names(), [])


# Run the tests when executed directly.
if __name__ == '__main__':
    unittest.main()
