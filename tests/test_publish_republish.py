# D-395: publishing a package again into a folder that already holds this media file's own sidecars replaces them (old ones to the Trash).
# Run with: PYTHONPATH=src:tests python3 -m unittest test_publish_republish
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only: no network and no real Trash are used."""
# errno names the error a drive without hard links gives.
import errno
# JSON for the staged manifest.
import json
# Path handles file locations.
from pathlib import Path
# shutil removes scratch folders.
import shutil
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest
# mock fakes the link call.
from unittest import mock

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The library code under test.
import library_metadata as library

# The media file's name used throughout.
NAME = 'Film (2020).mp4'
# Its stem.
STEM = 'Film (2020)'


# Tests of publishing the same package twice.
class RepublishTests(unittest.TestCase):
    # A scratch folder for each test.
    def setUp(self):
        # Make it.
        self.root = Path(tempfile.mkdtemp())
        # Remove it afterwards.
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The shared library folder.
        self.out = self.root / 'library'
        # Make it.
        self.out.mkdir()
        # Names given to the fake Trash.
        self.trashed = []

    # The fake Trash: records the name and the bytes, then removes the file or folder.
    def trash(self, path):
        # A folder is recorded by its name only.
        self.trashed.append((path.name, path.read_bytes() if path.is_file() else None))
        # Gone from where it was.
        shutil.rmtree(path) if path.is_dir() else path.unlink()

    # Makes a staged package holding version `tag` of every sidecar.
    def stage(self, tag):
        # A fresh staging folder.
        stage = Path(tempfile.mkdtemp(dir=self.root))
        # The files the package writes.
        for name in (f'{STEM}.jpg', f'{STEM}.nfo', f'{STEM}.mp4.vsmeta', 'poster.jpg'):
            # Content that says which run made it.
            (stage / name).write_bytes(f'{name}-{tag}'.encode())
        # The trick-play folder.
        (stage / f'{STEM}.trickplay').mkdir()
        # One image inside it.
        (stage / f'{STEM}.trickplay' / 'a.jpg').write_bytes(f'trick-{tag}'.encode())
        # The media file.
        (stage / NAME).write_bytes(f'media-{tag}'.encode())
        # The manifest.
        # A real package's manifest always names its media file (D-555 relies on that to know whose plain files are whose).
        (stage / 'manifest.json').write_text(json.dumps({'media': NAME, 'artwork': ['poster.jpg', f'{STEM}.jpg'], 'nfo_aliases': [f'{STEM}.nfo']}))
        # Its path.
        return stage

    # Publishes a staged package, returns the notes.
    def publish(self, tag, media=None):
        # Collect the Run Log lines.
        notes = []
        # Publish with the fake Trash.
        library.publish_flat_package(self.stage(tag), self.out, NAME, media, note=notes.append, trash=self.trash)
        # What was said.
        return notes

    # What the library folder holds: relative name to bytes (None for a folder).
    def snapshot(self):
        # Every file and folder, in order.
        return {p.relative_to(self.out).as_posix(): (p.read_bytes() if p.is_file() else None) for p in sorted(self.out.rglob('*'))}

    # Scenario: a second run into the same folder works and holds the new versions; the old ones went to the Trash.
    def test_second_run_replaces_own_sidecars(self):
        # First run.
        self.publish('one')
        # A second run replaces sidecars only, so remove the first media like a replace of the original would.
        (self.out / NAME).unlink()
        # A hand-made file.
        (self.out / f'{STEM}.srt').write_bytes(b'mine')
        # Another title.
        (self.out / 'Other.jpg').write_bytes(b'other')
        # Second run.
        notes = self.publish('two')
        # New versions are there.
        self.assertEqual((self.out / f'{STEM}.jpg').read_bytes(), f'{STEM}.jpg-two'.encode())
        # The folder too.
        self.assertEqual((self.out / f'{STEM}.trickplay' / 'a.jpg').read_bytes(), b'trick-two')
        # The manifest is the new one, under its plain name (D-553).
        self.assertTrue((self.out / 'manifest.json').is_file())
        self.assertFalse((self.out / f'{STEM}.manifest.json').exists())
        # Old versions were handed to the Trash, with their old bytes.
        self.assertIn((f'{STEM}.jpg', f'{STEM}.jpg-one'.encode()), self.trashed)
        # The old folder went too.
        self.assertIn((f'{STEM}.trickplay', None), self.trashed)
        # Untouched files.
        self.assertEqual((self.out / f'{STEM}.srt').read_bytes(), b'mine')
        # Another title.
        self.assertEqual((self.out / 'Other.jpg').read_bytes(), b'other')
        # The Run Log names the replaced files.
        self.assertTrue(any(line.startswith('Replaced ') and f'{STEM}.nfo' in line for line in notes))
        # No hidden leftovers beside the files.
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.startswith('.replaced-')], [])

    # Scenario: a successful run with a working Trash gives no "Could not move" line.
    def test_no_false_trash_warning(self):
        # First run, then a second one.
        self.publish('one')
        # Remove the media like a replace would.
        (self.out / NAME).unlink()
        # Second run.
        notes = self.publish('two')
        # No warning.
        self.assertFalse([line for line in notes if 'Could not move' in line])

    # Scenario: a Trash that always refuses never loses an earlier run's kept copy (three runs).
    def test_refusing_trash_keeps_every_copy(self):
        # A Trash that fails.
        def refuse(path):
            # Simulated refusal.
            raise OSError('no trash here')
        # Three runs, each replacing the previous one's files.
        for tag in ('one', 'two', 'three'):
            # The media is replaced by hand between runs.
            if (self.out / NAME).exists():
                # Remove it.
                (self.out / NAME).unlink()
            # Publish with the refusing Trash.
            library.publish_flat_package(self.stage(tag), self.out, NAME, None, note=lambda line: None, trash=refuse)
        # The kept copies of run one and run two both exist.
        kept = [p.read_bytes() for p in self.out.iterdir() if p.name.startswith('.replaced-') and p.is_file() and f'{STEM}.nfo' in p.name]
        # Both old nfo versions.
        self.assertEqual(sorted(kept), sorted([f'{STEM}.nfo-one'.encode(), f'{STEM}.nfo-two'.encode()]))

    # Scenario (#579): the holder folder for the old files cannot be made; each old file is kept beside the new ones, never left only in the working folder.
    def test_holder_folder_failure_keeps_old_files(self):
        # First run.
        self.publish('one')
        # The media is replaced by hand between runs.
        (self.out / NAME).unlink()
        # The real mkdir.
        real = Path.mkdir
        # A mkdir that refuses only the holder folder.
        def refuse_holder(path, *args, **kwargs):
            # Simulated failure.
            if path.name == '.earlier-run':
                raise OSError('no room')
            return real(path, *args, **kwargs)
        # Notes the run gives.
        notes = []
        # Second run with the holder folder refused.
        with mock.patch.object(Path, 'mkdir', refuse_holder):
            library.publish_flat_package(self.stage('two'), self.out, NAME, None, note=notes.append, trash=self.trash)
        # The old nfo from run one is kept beside the new files under a hidden name.
        kept = [p.read_bytes() for p in self.out.iterdir() if p.name.startswith('.replaced-') and f'{STEM}.nfo' in p.name]
        # Its bytes survived.
        self.assertEqual(kept, [f'{STEM}.nfo-one'.encode()])
        # The Run Log says so.
        self.assertTrue([line for line in notes if 'Could not move' in line])

    # Scenario: a step failing part-way puts every old file and folder back byte for byte.
    def test_failure_restores_everything(self):
        # First run.
        self.publish('one')
        # Remove the media so the second run can place it.
        (self.out / NAME).unlink()
        # What is there now.
        before = self.snapshot()
        # A media step that fails.
        def boom(path):
            # Simulated failure.
            raise RuntimeError('boom')
        # The second run fails.
        with self.assertRaises(RuntimeError):
            # Publish.
            self.publish('two', boom)
        # Same names and bytes as before.
        self.assertEqual(before, self.snapshot())
        # Nothing went to the Trash.
        self.assertEqual(self.trashed, [])

    # Scenario: a link with this title's name is never replaced.
    def test_symlink_is_not_replaced(self):
        # A target for the link.
        (self.out / 'elsewhere').write_bytes(b'x')
        # The link, named like a sidecar.
        (self.out / f'{STEM}.nfo').symlink_to('elsewhere')
        # Publishing hits the existing name and fails as before, without touching the target.
        with self.assertRaises(FileExistsError):
            # Publish.
            self.publish('one')
        # The target is unchanged.
        self.assertEqual((self.out / 'elsewhere').read_bytes(), b'x')

    # Scenario: another title's file whose name collides is kept: poster.jpg is not replaced and no copy with the stem is made (D-553).
    def test_other_titles_file_is_kept(self):
        # Another title's video is in the folder, so the folder is shared and a plain poster is not provably ours (D-555).
        (self.out / 'Other (2019).mkv').write_bytes(b'x')
        # Another title's bare poster.
        (self.out / 'poster.jpg').write_bytes(b'theirs')
        # Publish.
        self.publish('one')
        # Theirs is untouched.
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'theirs')
        # Ours is left out, and is NOT made with the stem in front (D-553).
        self.assertFalse((self.out / f'{STEM}-poster.jpg').exists())

    # Scenario (D-555): a loose poster.jpg in a folder that holds only this one title is this title's own (the usual one-folder-per-film layout), so it is replaced and the old one goes to the Trash.
    def test_lone_title_folder_poster_is_replaced(self):
        # A poster that is in the folder alone with no other video and no manifest.
        (self.out / 'poster.jpg').write_bytes(b'old poster')
        # Publish.
        self.publish('one')
        # Replaced.
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'poster.jpg-one')
        # The old one went to the Trash, not deleted for good.
        self.assertIn(('poster.jpg', b'old poster'), self.trashed)

    # Scenario: the media file itself is never replaced by this rule; an existing one still stops the publish and is restored.
    def test_existing_media_still_refused(self):
        # An existing media file.
        (self.out / NAME).write_bytes(b'original')
        # Publishing refuses.
        with self.assertRaises(FileExistsError):
            # Publish.
            self.publish('one')
        # The media is unchanged.
        self.assertEqual((self.out / NAME).read_bytes(), b'original')

    # Scenario: on a drive without hard links the sidecars are COPIED, so the staged package stays whole (D-399).
    def test_no_hard_links_copies_sidecars(self):
        # A staged package.
        stage = self.stage('one')
        # A link call that always says the drive has no hard links.
        def no_links(source, target, **kwargs):
            # The error a drive without hard links gives.
            raise OSError(errno.EXDEV, 'no hard links here')
        # Publish with the fake drive.
        with mock.patch('library_metadata.os.link', no_links):
            # The media is placed by the caller; the sidecars use the library's own step.
            library.publish_flat_package(stage, self.out, NAME, lambda media: shutil.copyfile(media, self.out / NAME),
                                         note=lambda line: None, trash=self.trash)
        # The new files are in the library.
        self.assertEqual((self.out / f'{STEM}.nfo').read_bytes(), f'{STEM}.nfo-one'.encode())
        # And every sidecar is still in the staged package, so a saved copy of it is whole.
        self.assertEqual((stage / f'{STEM}.nfo').read_bytes(), f'{STEM}.nfo-one'.encode())
        # The poster too.
        self.assertTrue((stage / 'poster.jpg').is_file())
        # A name taken by a link is still never replaced on such a drive.
        (self.out / 'taken.nfo').symlink_to('elsewhere')
        # Copying refuses to replace it.
        with mock.patch('library_metadata.os.link', no_links), self.assertRaises(FileExistsError):
            # Publish.
            library.publish_sidecar(stage / f'{STEM}.nfo', self.out / 'taken.nfo')

    # Scenario: the Trash step is the very last step: when anything is handed to the Trash, the new media and sidecars are in place.
    def test_trash_is_last_step(self):
        # First run, then remove the media like a replace would.
        self.publish('one')
        # Gone.
        (self.out / NAME).unlink()
        # What the library held at the moment each old file was trashed.
        seen = []
        # A Trash that looks around before it removes the old file.
        def watching(path):
            # The new media and the new sidecar are both there already.
            seen.append(((self.out / NAME).is_file(), (self.out / f'{STEM}.nfo').read_bytes()))
            # Then the normal fake Trash.
            self.trash(path)
        # Second run.
        library.publish_flat_package(self.stage('two'), self.out, NAME, None, note=lambda line: None, trash=watching)
        # Something was trashed.
        self.assertTrue(seen)
        # Every time, the media and the new nfo were already in place.
        self.assertEqual(set(seen), {(True, f'{STEM}.nfo-two'.encode())})

    # Scenario: a log line failing (before or after the Trash step) never undoes a finished publish.
    def test_failing_log_line_keeps_new_files(self):
        # A Trash that refuses, so the last note is written too.
        def refuse(path):
            # Simulated refusal.
            raise OSError('no trash')
        # Run one.
        self.publish('one')
        # Remove the media.
        (self.out / NAME).unlink()
        # A note callback that always fails.
        def bad_note(line):
            # Simulated failure.
            raise RuntimeError('late')
        # No error comes out and the new file stays.
        library.publish_flat_package(self.stage('two'), self.out, NAME, None, note=bad_note, trash=refuse)
        # The new version is in place.
        self.assertEqual((self.out / f'{STEM}.nfo').read_bytes(), f'{STEM}.nfo-two'.encode())
        # The new media is in place.
        self.assertEqual((self.out / NAME).read_bytes(), b'media-two')

    # Scenario: an old manifest replaced under the lookup rule (D-376) is kept aside and goes to the Trash like the other old files.
    def test_old_manifest_goes_to_trash(self):
        # First run.
        self.publish('one')
        # Remove the media.
        (self.out / NAME).unlink()
        # Second run with a lookup role, so the manifest takes the lookup swap path.
        library.publish_flat_package(self.stage('two'), self.out, NAME, None, note=lambda line: None,
                                     replace_roles={'poster'}, trash=self.trash)
        # The old manifest was handed to the Trash under its own name.
        self.assertIn('manifest.json', [name for name, _ in self.trashed])
        # The new one is in place.
        self.assertTrue((self.out / 'manifest.json').is_file())

    # Scenario: an old picture replaced under the lookup rule (D-376) goes to the Trash with its old bytes, never deleted for good (review finding).
    def test_replaced_picture_goes_to_trash(self):
        # First run.
        self.publish('one')
        # Remove the media.
        (self.out / NAME).unlink()
        # Second run with a lookup role, so the poster takes the lookup swap path.
        library.publish_flat_package(self.stage('two'), self.out, NAME, None, note=lambda line: None,
                                     replace_roles={'poster'}, trash=self.trash)
        # The old poster went to the Trash under its own name, with the first run's bytes.
        self.assertIn(('poster.jpg', b'poster.jpg-one'), self.trashed)
        # The new poster is in place.
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'poster.jpg-two')

    # Scenario: a package kept after a failed publish holds .plexignore and .ignore files and takes the next free number.
    def test_unpublished_folder_has_ignore_files(self):
        # A package folder.
        package = self.root / 'package'
        # Make it.
        package.mkdir()
        # A media file in it.
        (package / NAME).write_bytes(b'media')
        # Keep it.
        saved, failed = library.keep_unpublished_package(package, self.out, STEM)
        # The name and the files.
        self.assertEqual(saved.name, f'{STEM} (not published)')
        # Both ignore files skip everything.
        self.assertEqual((saved / '.plexignore').read_text(), '*\n')
        # Jellyfin's file.
        self.assertEqual((saved / '.ignore').read_text(), '*\n')
        # The media is still there and nothing failed.
        self.assertEqual(((saved / NAME).read_bytes(), failed), (b'media', []))
        # A second kept package takes number 2.
        (self.root / 'package').mkdir()
        # Keep again.
        again, _ = library.keep_unpublished_package(self.root / 'package', self.out, STEM)
        # Numbered.
        self.assertEqual(again.name, f'{STEM} (not published) 2')


# Tests of two staged files that end up with the same final name (the owner's "fanart.jpg" and "<name>-fanart.jpg" clash).
class DuplicateNameTests(unittest.TestCase):
    # A scratch folder for each test.
    def setUp(self):
        # Make it.
        self.root = Path(tempfile.mkdtemp())
        # Remove it afterwards.
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The shared library folder.
        self.out = self.root / 'library'
        # Make it.
        self.out.mkdir()
        # Names given to the fake Trash.
        self.trashed = []

    # The fake Trash: records the name and removes the file.
    def trash(self, path):
        # Remember the name.
        self.trashed.append(path.name)
        # Gone from where it was.
        path.unlink()

    # Stages a package holding both "folder.jpg" and "<stem>-folder.jpg" (the same picture). Since D-553 the plain fanart name is no longer prefixed, so the guard is tested with folder.jpg, which still is.
    def stage(self, tag):
        # A fresh staging folder.
        stage = Path(tempfile.mkdtemp(dir=self.root))
        # Both pictures, the media and the manifest listing both pictures.
        for name in ('folder.jpg', f'{STEM}-folder.jpg', NAME):
            # Content that says which run made it.
            (stage / name).write_bytes(f'{name}-{tag}'.encode())
        # The manifest.
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['folder.jpg', f'{STEM}-folder.jpg'], 'nfo_aliases': []}))
        # Its path.
        return stage

    # Scenario: the same run stages two files with one final name: it is published ONCE and the publish works.
    def test_same_run_duplicate_name_published_once(self):
        # Collect the Run Log lines.
        notes = []
        # Used to fail with FileExistsError.
        library.publish_flat_package(self.stage('one'), self.out, NAME, None, note=notes.append, trash=self.trash)
        # The picture is there once, and the media.
        self.assertEqual(sorted(p.name for p in self.out.iterdir() if p.name.endswith('.jpg')), [f'{STEM}-folder.jpg'])
        # The file already named after the media wins.
        self.assertEqual((self.out / f'{STEM}-folder.jpg').read_bytes(), f'{STEM}-folder.jpg-one'.encode())
        # The media was published.
        self.assertTrue((self.out / NAME).is_file())
        # The saved manifest lists the name once.
        saved = json.loads((self.out / f'manifest.json').read_text())
        # Once.
        self.assertEqual(saved['artwork'], [f'{STEM}-folder.jpg'])
        # The Run Log says it.
        self.assertTrue(any('same name' in line for line in notes))

    # Scenario: the same again into a folder holding an earlier run's file: replaced per D-395, old one to the Trash, other title untouched.
    def test_earlier_run_with_duplicate_name_is_replaced(self):
        # First run.
        library.publish_flat_package(self.stage('one'), self.out, NAME, None, trash=self.trash)
        # The media is replaced by hand between runs.
        (self.out / NAME).unlink()
        # Another title's picture.
        (self.out / 'Other-folder.jpg').write_bytes(b'other')
        # Second run.
        library.publish_flat_package(self.stage('two'), self.out, NAME, None, trash=self.trash)
        # New bytes in place.
        self.assertEqual((self.out / f'{STEM}-folder.jpg').read_bytes(), f'{STEM}-folder.jpg-two'.encode())
        # The old one went to the Trash once.
        self.assertEqual(self.trashed.count(f'{STEM}-folder.jpg'), 1)
        # Another title untouched.
        self.assertEqual((self.out / 'Other-folder.jpg').read_bytes(), b'other')

    # Scenario: another title's file with the name is never replaced, and the message names the file in plain words.
    def test_other_titles_file_is_refused_with_plain_message(self):
        # A file of that name that is not this title's (a link, so the earlier-run rule skips it).
        (self.root / 'x').write_bytes(b'x')
        # The link.
        (self.out / f'{STEM}-folder.jpg').symlink_to(self.root / 'x')
        # The publish refuses.
        with self.assertRaises(FileExistsError) as caught:
            library.publish_flat_package(self.stage('one'), self.out, NAME, None, trash=self.trash)
        # The message names the file.
        self.assertIn(f'{STEM}-folder.jpg', str(caught.exception))
        # Plain words.
        self.assertIn('already has', str(caught.exception))
        # The link is untouched.
        self.assertTrue((self.out / f'{STEM}-folder.jpg').is_symlink())


# Run when called directly.
if __name__ == '__main__':
    # Start the tests.
    unittest.main()
