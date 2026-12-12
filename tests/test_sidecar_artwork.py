# D-375 (#554): season pictures are named for the season, sidecar pictures are never shrunk, and catalog pictures are asked for at full size.
# Run with: PYTHONPATH=src:tests python3 -m unittest test_sidecar_artwork
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files and stand-in servers only: no network is used, so the live Apple and TMDB answers are not tested."""
# SHA-256 compares picture bytes.
import hashlib
# The staged manifest is JSON.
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
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The tests folder too.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The library code under test.
import library_metadata as library
# Fixtures that make test pictures.
import picture_fixtures as pf
# Shared base class that makes generated media files.
import test_container_faults as base
# The worker module (remux and keep_recording_details).
import remux_helper as worker

# A small real JPEG start and PNG signature, padded: enough for the byte checks, since catalog_artwork looks at the first bytes only.
JPEG = b'\xff\xd8\xff\xe0' + b'J' * 200
# A PNG.
PNG = b'\x89PNG\r\n\x1a\n' + b'P' * 200


# A stand-in for an opened web response.
class Reply:
    # Keeps the address and the body.
    def __init__(self, url, body):
        # Where the answer came from.
        self.url, self.body = url, body

    # Context-manager entry: the reply itself.
    def __enter__(self):
        # Return self.
        return self

    # Context-manager exit: nothing to close.
    def __exit__(self, *details):
        # Do not hide errors.
        return False

    # The final address.
    def geturl(self):
        # Same as asked.
        return self.url

    # The body, at most `count` bytes.
    def read(self, count):
        # Slice.
        return self.body[:count]


# A stand-in opener: answers each address from a dict, and fails for the ones listed as missing.
class FakeOpener:
    # answers maps an address to bytes; other addresses fail.
    def __init__(self, answers):
        # The answers and the addresses asked, in order.
        self.answers, self.asked = answers, []

    # The same call the real opener has.
    def open(self, target, timeout=None):
        # Remember what was asked.
        self.asked.append(target)
        # An unknown address fails like a refused request.
        if target not in self.answers:
            # An OSError, as urllib would raise.
            raise OSError('not found')
        # The stand-in reply.
        return Reply(target, self.answers[target])


# Protects the address rewriting that asks Apple and TMDB for the full-size picture.
class FullSizeAddress(unittest.TestCase):
    # Scenario: Apple's 100 pixel thumbnail address becomes the large one. Failure means thumbnails keep being used.
    def test_apple_sizes_become_large(self):
        # Each case: given address, expected address.
        base_url = 'https://is1-ssl.mzstatic.com/image/thumb/Video/v4/ab/cd/Source/'
        # The plain, quality and other styles.
        for given, wanted in [('100x100bb.jpg', '3000x3000bb.jpg'), ('100x100bb-60.jpg', '3000x3000bb.jpg'),
                              ('600x338sr.png', '3000x3000sr.png'), ('100x100.jpg', '3000x3000.jpg')]:
            # Name the failing case.
            with self.subTest(given):
                # Rewritten.
                self.assertEqual(library.full_size_artwork_url(base_url + given), base_url + wanted)
                # Still an allowed address.
                self.assertTrue(library.artwork_address_allowed(library.full_size_artwork_url(base_url + given)))

    # Scenario: TMDB sizes become "original"; other and unrecognised addresses are untouched.
    def test_tmdb_original_and_others_untouched(self):
        # TMDB.
        self.assertEqual(library.full_size_artwork_url('https://image.tmdb.org/t/p/w1280/abc.jpg'),
                         'https://image.tmdb.org/t/p/original/abc.jpg')
        # Still allowed.
        self.assertTrue(library.artwork_address_allowed('https://image.tmdb.org/t/p/original/abc.jpg'))
        # Untouched cases.
        for url in ['https://coverartarchive.org/release/1/front.jpg', 'https://example.com/100x100bb.jpg',
                    'https://is1-ssl.mzstatic.com/image/thumb/Video/v4/ab/cover', 'not an address']:
            # Name the case.
            with self.subTest(url):
                # Unchanged.
                self.assertEqual(library.full_size_artwork_url(url), url)


# Protects the fetch that tries the large picture first and falls back to the small one with a plain note.
class FetchFullSize(unittest.TestCase):
    # The thumbnail address used below.
    SMALL = 'https://is1-ssl.mzstatic.com/image/thumb/V/x/100x100bb.jpg'

    # Scenario: the large address answers. Expectation: its bytes, no note, and only one request.
    def test_large_picture_used(self):
        # Large address answers.
        opener = FakeOpener({'https://is1-ssl.mzstatic.com/image/thumb/V/x/3000x3000bb.jpg': JPEG})
        # Fetch.
        extension, image, note = library.catalog_artwork_full(self.SMALL, opener=opener)
        # The large picture, no note.
        self.assertEqual((extension, image, note), ('.jpg', JPEG, None))
        # One request.
        self.assertEqual(len(opener.asked), 1)

    # Scenario: the large address fails. Expectation: the small one is used and the note says so.
    def test_fallback_says_so(self):
        # Only the small one answers.
        opener = FakeOpener({self.SMALL: PNG})
        # Fetch.
        extension, image, note = library.catalog_artwork_full(self.SMALL, opener=opener)
        # The small picture and the plain sentence.
        self.assertEqual((extension, image), ('.png', PNG))
        # The sentence.
        self.assertEqual(note, 'The larger picture could not be fetched; the small one was used.')
        # Large first, then small.
        self.assertEqual(len(opener.asked), 2)

    # Scenario: the large address answers with something that is not JPEG or PNG. Expectation: fall back.
    def test_not_a_picture_falls_back(self):
        # Large answers with HTML.
        opener = FakeOpener({'https://is1-ssl.mzstatic.com/image/thumb/V/x/3000x3000bb.jpg': b'<html>', self.SMALL: JPEG})
        # Fetch.
        _, image, note = library.catalog_artwork_full(self.SMALL, opener=opener)
        # The small picture is used.
        self.assertEqual(image, JPEG)
        # And said.
        self.assertTrue(note)


# Protects the names and the keep-existing rule for season pictures in a flat package.
class FlatSeasonPicture(unittest.TestCase):
    # Makes the scratch folders.
    def setUp(self):
        # Scratch folder.
        self.base = Path(tempfile.mkdtemp())
        # Removed afterwards.
        self.addCleanup(shutil.rmtree, self.base)
        # The shared show folder.
        self.out = self.base / 'show'
        # Create it.
        self.out.mkdir()

    # Stages one episode with a poster and a season poster, then publishes it flat. Returns the notes and the manifest.
    def publish(self, episode, season_bytes=b'season', fail_media=False):
        # Staging folder.
        stage = Path(tempfile.mkdtemp(dir=self.base))
        # The media file name.
        name = f'Show S39E{episode:02d}.mp4'
        # The media.
        (stage / name).write_bytes(b'x')
        # The pictures.
        (stage / 'poster.jpg').write_bytes(JPEG)
        # The season picture.
        (stage / 'season39-poster.jpg').write_bytes(season_bytes)
        # The manifest.
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['poster.jpg', 'season39-poster.jpg'], 'nfo_aliases': []}))
        # Notes collected here.
        notes = []
        # A media publisher that can fail, to test the undo.
        def media(path):
            # Fail on request.
            if fail_media:
                # Simulated failure.
                raise RuntimeError('boom')
            # Normal placement.
            library.publish_file(path, self.out / name)
        # Publish.
        try:
            # Flat publish.
            library.publish_flat_package(stage, self.out, name, media, note=notes.append)
        # The failure case is checked by the caller.
        except RuntimeError:
            # Nothing to return.
            return notes, None
        # Read the manifest as published.
        return notes, json.loads((self.out / f'Show S39E{episode:02d}.manifest.json').read_text())

    # Scenario: the season picture has its bare name; the poster keeps the prefix. Failure means the old prefixed name came back.
    def test_season_picture_has_bare_name(self):
        # Publish one episode.
        _, manifest = self.publish(12)
        # Bare season name, prefixed poster.
        self.assertTrue((self.out / 'season39-poster.jpg').is_file())
        # The poster keeps the file name in front.
        self.assertTrue((self.out / 'Show S39E12-poster.jpg').is_file())
        # No prefixed season file.
        self.assertFalse((self.out / 'Show S39E12-season39-poster.jpg').exists())
        # The manifest lists the names used.
        self.assertEqual(manifest['artwork'], ['Show S39E12-poster.jpg', 'season39-poster.jpg'])

    # Scenario: a second episode finds the season picture already there. Expectation: kept, not overwritten, said in the notes and the manifest.
    def test_existing_season_picture_is_kept(self):
        # First episode writes it.
        self.publish(11, b'first')
        # Second episode brings different bytes.
        notes, manifest = self.publish(12, b'second')
        # The first one stays.
        self.assertEqual((self.out / 'season39-poster.jpg').read_bytes(), b'first')
        # The notes say so.
        self.assertTrue(any('season39-poster.jpg' in line and 'Kept' in line for line in notes))
        # The manifest says so.
        self.assertEqual(manifest['kept_existing_artwork'], ['season39-poster.jpg'])

    # Scenario: a later failure undoes the run. Expectation: the kept season picture (not written by this run) stays; this run's own files go.
    def test_undo_does_not_remove_a_kept_picture(self):
        # Another episode wrote it.
        self.publish(11, b'first')
        # This run fails at the media step.
        self.publish(12, b'second', fail_media=True)
        # The kept picture is still there with its bytes.
        self.assertEqual((self.out / 'season39-poster.jpg').read_bytes(), b'first')
        # This run's poster was removed.
        self.assertFalse((self.out / 'Show S39E12-poster.jpg').exists())

    # Scenario: a failure after this run wrote the season picture. Expectation: it is removed again, since this run wrote it.
    def test_undo_removes_a_season_picture_this_run_wrote(self):
        # First run fails.
        self.publish(11, b'first', fail_media=True)
        # Nothing is left.
        self.assertFalse((self.out / 'season39-poster.jpg').exists())


# Skip unless the picture tools exist.
@unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
# Protects: sidecar pictures are written byte for byte and never shrunk, in a folder package, with the season picture bare.
class FolderPackagePictures(base.GeneratedFileTests):
    # Reuse the source maker.
    source = base.CoverPackageTests.source

    # Compile the picture helper once.
    @classmethod
    def setUpClass(cls):
        # Helper build.
        pf.helper()

    # Scenario: large JPEG and PNG pictures for every role come out identical, and the season picture is bare.
    def test_large_pictures_byte_for_byte_and_season_bare(self):
        # A source recording.
        source, _ = self.source(1)
        # The remuxed media the package is built from.
        target = source.parent / 'pkg' / 'The Show s39e12.mp4'
        # Folder.
        target.parent.mkdir()
        # Remux.
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        # Its record, made an episode.
        record = worker.library.from_embedded(target, worker.probe, None)
        # An episode of season 39.
        record.update(type='episode', show='The Show', season=39, episode=12, title='Ep')
        # Big pictures: 6000 pixels wide, over the 5000 cover limit.
        jpg = pf.make('big.jpg', '6000x4000', 'rgb(200,60,20)', folder=self.folder).read_bytes()
        # A big PNG.
        png = pf.make('big.png', '5200x3000', 'rgb(20,60,200)', folder=self.folder).read_bytes()
        # One per role.
        art = {'poster.jpg': jpg, 'fanart.jpg': jpg, 'landscape.png': png, 'clearlogo.png': png, 'season39-poster.jpg': jpg}
        # Build the package.
        folder = source.parent / 'out'
        # Package it.
        worker.library.package(target, folder, record, worker.probe, dict(art), faststart=worker.layout_step(True))
        # Each role, with its aliases, is identical to what was given.
        for name, data in art.items():
            # Name the case.
            with self.subTest(name):
                # Same bytes.
                self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), hashlib.sha256(data).hexdigest())
        # The season picture sits under its bare name in the package folder.
        self.assertTrue((folder / 'season39-poster.jpg').is_file())

    # Scenario: a WebP poster over 5000 pixels converted for the sidecar keeps its full size.
    def test_converted_sidecar_keeps_full_size(self):
        # A wide WebP.
        webp = pf.make('wide.webp', '6000x2000', 'rgb(10,200,90)', folder=self.folder)
        # Convert as a poster would be.
        extension, data, _ = worker.library.chosen_poster(webp)
        # Measure the JPEG.
        info = __import__('chapter_pictures').jpeg_info(data)
        # Not scaled down to 5000.
        self.assertEqual((extension, info['width'], info['height']), ('.jpg', 6000, 2000))


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # Start unittest.
    unittest.main()
