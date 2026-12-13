# D-395: publishing a package again into a folder that already holds this media file's own sidecars replaces them (old ones to the Trash).
# Run with: PYTHONPATH=src:tests python3 -m unittest test_publish_republish
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only: no network and no real Trash are used."""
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

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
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
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['poster.jpg', f'{STEM}.jpg'], 'nfo_aliases': [f'{STEM}.nfo']}))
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
        # The manifest is the new one.
        self.assertTrue((self.out / f'{STEM}.manifest.json').is_file())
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

    # Scenario: another title's file whose name collides is kept: poster.jpg is renamed with the stem, never replaced.
    def test_other_titles_file_is_kept(self):
        # Another title's bare poster.
        (self.out / 'poster.jpg').write_bytes(b'theirs')
        # Publish.
        self.publish('one')
        # Theirs is untouched.
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'theirs')
        # Ours has the stem.
        self.assertTrue((self.out / f'{STEM}-poster.jpg').is_file())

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


# Run when called directly.
if __name__ == '__main__':
    # Start the tests.
    unittest.main()
