# D-553: backdrop, fanart, landscape, manifest, movie and poster are never made with the media name in front.
# Run with: PYTHONPATH=src/engine:tests python3 -m unittest test_plain_library_names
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

# Make the application source and the test helpers importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The library code under test.
import library_metadata as library
# Real-media helpers (skipped when the tools are missing).
import picture_fixtures as pf
import test_container_faults as base
import remux_helper as worker

# The media file's name used throughout.
NAME = 'Film (2020).mp4'
# Its stem.
STEM = 'Film (2020)'
# The six plain names, as the owner listed them.
SIX = ('backdrop', 'fanart', 'landscape', 'manifest', 'movie', 'poster')


# Tests of the names (the name checks need no media file).
class NameRuleTests(unittest.TestCase):
    # The checker for the banned names.
    def test_media_name_in_front_of_a_plain_name_is_recognised(self):
        for role, ending in (('folder', 'jpg'), ('backdrop', 'jpg'), ('fanart', 'png'), ('landscape', 'jpg'), ('manifest', 'json'), ('movie', 'nfo'), ('poster', 'jpeg')):
            for separator in ('-', '.', '_'):
                with self.subTest(role=role, separator=separator):
                    self.assertTrue(library.media_name_prefixed(f'{STEM}{separator}{role}.{ending}', STEM))
        # The plain names, the poster copy, the NFO and another title's names are not.
        for name in ('poster.jpg', 'folder.jpg', 'manifest.json', 'movie.nfo', f'{STEM}.jpg', f'{STEM}.nfo', f'{STEM}-logo.png', 'Other-poster.jpg'):
            with self.subTest(name=name):
                self.assertFalse(library.media_name_prefixed(name, STEM))


# Tests of publishing into a folder.
class FlatPublishTests(unittest.TestCase):
    # A scratch folder for each test.
    def setUp(self):
        # Make it.
        self.root = Path(tempfile.mkdtemp())
        # Remove it afterwards.
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The library folder.
        self.out = self.root / 'library'
        # Make it.
        self.out.mkdir()
        # Names given to the fake Trash.
        self.trashed = []

    # The fake Trash: records the name, then removes the file.
    def trash(self, path):
        # Record.
        self.trashed.append(path.name)
        # Gone.
        path.unlink()

    # Makes a staged package like the new package() makes it.
    def stage(self, tag, media='Film (2020).mp4'):
        # A fresh staging folder.
        stage = Path(tempfile.mkdtemp(dir=self.root))
        # The files the package writes now: no media-name copies of the six names.
        art = ['poster.jpg', 'folder.jpg', 'fanart.jpg', 'landscape.jpg', 'backdrop.jpg']
        # Write them.
        for name in art + [f'{Path(media).stem}.nfo']:
            (stage / name).write_bytes(f'{name}-{tag}'.encode())
        # The media.
        (stage / media).write_bytes(f'media-{tag}'.encode())
        # The manifest names its media file.
        (stage / 'manifest.json').write_text(json.dumps({'media': media, 'artwork': art, 'nfo_aliases': [f'{Path(media).stem}.nfo']}))
        # Its path.
        return stage

    # Publishes, returns the notes.
    def publish(self, tag, media='Film (2020).mp4'):
        # Run Log lines.
        notes = []
        # Publish with the fake Trash.
        library.publish_flat_package(self.stage(tag, media), self.out, media, None, note=notes.append, trash=self.trash)
        # What was said.
        return notes

    # Scenario: the six names come out plain, and nothing carries the media name in front.
    def test_plain_names_only(self):
        self.publish('a')
        names = sorted(path.name for path in self.out.iterdir())
        self.assertEqual(names, sorted(['poster.jpg', 'folder.jpg', 'fanart.jpg', 'landscape.jpg', 'backdrop.jpg', 'manifest.json', f'{STEM}.nfo', NAME]))
        self.assertFalse([name for name in names if library.media_name_prefixed(name, STEM)])

    # Scenario: the same package again replaces this title's own plain files; the old ones go to the Trash.
    def test_second_run_replaces_own_plain_files(self):
        self.publish('a')
        # The second run has to remove the media file of the first (the real flow does so through the Trash); simulate that.
        (self.out / NAME).unlink()
        notes = self.publish('b')
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'poster.jpg-b')
        self.assertEqual(json.loads((self.out / 'manifest.json').read_text())['media'], NAME)
        self.assertIn('poster.jpg', self.trashed)
        self.assertIn('manifest.json', self.trashed)
        self.assertTrue(any('Replaced' in line for line in notes), notes)

    # Scenario: a plain file that belongs to another title is kept and named, never replaced.
    def test_other_titles_plain_file_is_kept(self):
        (self.out / 'poster.jpg').write_bytes(b'other title poster')
        (self.out / 'manifest.json').write_text(json.dumps({'media': 'Other.mp4', 'artwork': []}))
        notes = self.publish('a')
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'other title poster')
        self.assertEqual(json.loads((self.out / 'manifest.json').read_text())['media'], 'Other.mp4')
        self.assertEqual(self.trashed, [])
        self.assertTrue(any('already in the folder' in line and 'poster.jpg' in line for line in notes), notes)
        # Its own other files were still published, and no prefixed copy was made.
        self.assertTrue((self.out / 'fanart.jpg').is_file())
        self.assertFalse((self.out / f'{STEM}-poster.jpg').exists())
        self.assertFalse((self.out / f'{STEM}.manifest.json').exists())

    # Scenario: this title's old prefixed files from an earlier build go to the Trash and are named; another title's are untouched.
    def test_old_prefixed_files_are_retired_to_the_trash(self):
        for name in (f'{STEM}-fanart.jpg', f'{STEM}.manifest.json', f'{STEM}-poster.png', 'Other (2021)-fanart.jpg'):
            (self.out / name).write_bytes(b'old')
        # D-555: only files this title's earlier manifest LISTS are retired, so the earlier manifest names the two pictures.
        (self.out / f'{STEM}.manifest.json').write_text(json.dumps({'media': NAME, 'artwork': [f'{STEM}-fanart.jpg', f'{STEM}-poster.png']}))
        notes = self.publish('a')
        self.assertEqual(sorted(self.trashed), sorted([f'{STEM}-fanart.jpg', f'{STEM}.manifest.json', f'{STEM}-poster.png']))
        self.assertTrue((self.out / 'Other (2021)-fanart.jpg').is_file())
        self.assertTrue(any('no longer used' in line for line in notes), notes)

    # Scenario: with no Trash the old prefixed files stay and are named.
    def test_old_prefixed_files_without_a_trash_are_named_not_touched(self):
        (self.out / f'{STEM}-fanart.jpg').write_bytes(b'old')
        notes = []
        library.publish_flat_package(self.stage('a'), self.out, NAME, None, note=notes.append)
        self.assertTrue((self.out / f'{STEM}-fanart.jpg').is_file())
        self.assertTrue(any(f'{STEM}-fanart.jpg' in line for line in notes), notes)

    # Scenario (D-559): an earlier run's "<stem>-folder.jpg" and "<stem>.jpg" (listed by its plain manifest.json) go to the Trash, a person's
    # own unlisted "<stem>.jpg" and another title's files stay, and plain folder.jpg is published.
    def test_old_folder_copies_are_retired_when_listed(self):
        for name in (f'{STEM}-folder.jpg', f'{STEM}.jpg', 'Other (2021)-folder.jpg', 'Other (2021).jpg'):
            (self.out / name).write_bytes(b'old')
        (self.out / 'manifest.json').write_text(json.dumps({'media': NAME, 'artwork': [f'{STEM}-folder.jpg', f'{STEM}.jpg', 'poster.jpg']}))
        self.publish('a')
        self.assertIn(f'{STEM}-folder.jpg', self.trashed)
        self.assertIn(f'{STEM}.jpg', self.trashed)
        self.assertTrue((self.out / 'folder.jpg').is_file())
        self.assertTrue((self.out / 'Other (2021)-folder.jpg').is_file())
        self.assertTrue((self.out / 'Other (2021).jpg').is_file())

    # Scenario (D-559): a "<stem>.jpg" nobody listed may be the person's own cover, so it is never touched.
    def test_unlisted_bare_picture_is_never_touched(self):
        (self.out / f'{STEM}.jpg').write_bytes(b'mine')
        self.publish('a')
        self.assertEqual((self.out / f'{STEM}.jpg').read_bytes(), b'mine')
        self.assertEqual(self.trashed, [])

    # Scenario (D-559): re-packaging replaces this title's own folder.jpg; in a shared folder another title's folder.jpg is kept.
    def test_own_folder_jpg_replaced_and_others_kept(self):
        self.publish('a')
        (self.out / NAME).unlink()
        self.publish('b')
        self.assertEqual((self.out / 'folder.jpg').read_bytes(), b'folder.jpg-b')
        self.assertIn('folder.jpg', self.trashed)
        # Shared folder: another title's folder.jpg stays and a note says so.
        other = Path(tempfile.mkdtemp(dir=self.root))
        (other / 'folder.jpg').write_bytes(b'theirs')
        (other / 'manifest.json').write_text(json.dumps({'media': 'Other.mp4', 'artwork': []}))
        notes = []
        library.publish_flat_package(self.stage('c'), other, NAME, None, note=notes.append, trash=self.trash)
        self.assertEqual((other / 'folder.jpg').read_bytes(), b'theirs')
        self.assertTrue(any('already in the folder' in line and 'folder.jpg' in line for line in notes), notes)
        self.assertFalse((other / f'{STEM}-folder.jpg').exists())
        self.assertFalse((other / f'{STEM}.jpg').exists())

    # Scenario (D-559): an episode in a shared season folder ends with plain folder.jpg and no media-named picture copies.
    def test_episode_in_shared_season_folder(self):
        (self.out / 'Show s01e01.mp4').write_bytes(b'ep1')
        self.publish('a', media='Show s01e02.mp4')
        names = sorted(path.name for path in self.out.iterdir())
        self.assertIn('folder.jpg', names)
        self.assertFalse([n for n in names if n.startswith('Show s01e02') and n.endswith(('.jpg', '.png'))], names)


# Tests of the real package folder.
@unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
class PackageFolderTests(base.GeneratedFileTests):
    # Reuse the source maker.
    source = base.CoverPackageTests.source

    # Compile the picture helper once.
    @classmethod
    def setUpClass(cls):
        # Helper build.
        pf.helper()

    # Scenario: the package holds the plain names only; original subtitles sit beside the video as <name>.<language>.<ending>; no
    # subtitle folder, no draft, no review file.
    def test_package_has_plain_names_and_flat_subtitle_files(self):
        source, _ = self.source(1)
        target = source.parent / 'pkg' / 'The Film.mp4'
        target.parent.mkdir()
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        record = worker.library.from_embedded(target, worker.probe, None)
        record.update(type='movie', title='The Film')
        jpg = pf.make('big.jpg', '1200x800', 'rgb(200,60,20)', folder=self.folder).read_bytes()
        art = {'poster.jpg': jpg, 'fanart.jpg': jpg, 'landscape.jpg': jpg, 'backdrop.jpg': jpg}
        # A working subtitle folder like a job makes.
        work = target.with_name(target.name + '.subtitles')
        work.mkdir()
        (work / '03.en.sup').write_bytes(b'PGS en')
        (work / '04.es-419.sup').write_bytes(b'PGS es')
        for name in ('03.en.ocr-draft.srt', '03.en.ocr-draft.ttml', '03.en.ocr-review.json'):
            (work / name).write_bytes(b'work')
        (work / 'manifest.json').write_text(json.dumps([
            {'file': '03.en.sup', 'source_stream_index': 2, 'language': 'en'},
            {'file': '04.es-419.sup', 'source_stream_index': 3, 'language': 'es-419'}]))
        folder = source.parent / 'out'
        worker.library.package(target, folder, record, worker.probe, dict(art), faststart=worker.layout_step(True),
                               subtitle_sidecars=work)
        names = sorted(path.name for path in folder.iterdir())
        for role in ('backdrop', 'fanart', 'landscape', 'poster'):
            self.assertIn(f'{role}.jpg', names)
        self.assertIn('manifest.json', names)
        self.assertIn('movie.nfo', names)
        self.assertIn('folder.jpg', names)
        self.assertNotIn('The Film.jpg', names)
        self.assertNotIn('The Film-folder.jpg', names)
        self.assertFalse([name for name in names if worker.library.media_name_prefixed(name, 'The Film')], names)
        self.assertIn('The Film.en.sup', names)
        self.assertIn('The Film.es-419.sup', names)
        self.assertNotIn('The Film.mp4.subtitles', names)
        self.assertFalse([name for name in names if 'ocr' in name], names)


if __name__ == '__main__':
    unittest.main()
