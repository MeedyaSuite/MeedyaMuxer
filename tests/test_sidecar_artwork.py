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
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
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


# Protects the address rewriting that asks Apple and TMDB for the biggest picture (D-376).
class FullSizeAddress(unittest.TestCase):
    # Scenario: Apple's thumbnail address gives the ordered list of large forms, never the thumbnail itself.
    def test_apple_sizes_become_large_and_never_the_thumbnail(self):
        # Where the picture lives.
        base_url = 'https://is1-ssl.mzstatic.com/image/thumb/Video/v4/ab/cd/Source/'
        # Given segment and style letters.
        for given, style in [('100x100bb.jpg', 'bb'), ('100x100bb-60.jpg', 'bb'), ('600x338sr.png', 'sr'), ('100x100.jpg', '')]:
            # Name the case.
            with self.subTest(given):
                # The candidates.
                found = library.artwork_candidates(base_url + given)
                # Extension kept.
                ext = given.rsplit('.', 1)[1]
                # Order: 3000, 2000, 1400, then the do-not-resize form.
                self.assertEqual(found, [base_url + f'3000x3000{style}.{ext}', base_url + f'2000x2000{style}.{ext}',
                                         base_url + f'1400x1400{style}.{ext}', base_url + f'100000x100000-999.{ext}'])
                # The thumbnail is not one of them.
                self.assertNotIn(base_url + given, found)
                # All still allowed.
                self.assertTrue(all(library.artwork_address_allowed(x) for x in found))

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


# A JPEG header of a given size: start-of-image, one start-of-frame segment, padding. picture_size reads only this.
def jpeg_of(width, height):
    # SOF0: marker, length 17, precision 8, height, width, 3 components.
    frame = b'\xff\xc0\x00\x11\x08' + height.to_bytes(2, 'big') + width.to_bytes(2, 'big') + b'\x03' + b'\x00' * 9
    # With a JPEG start and tail.
    return b'\xff\xd8' + frame + b'\xff\xd9'


# Protects the fetch that tries the large forms in order and never uses a small picture.
class FetchFullSize(unittest.TestCase):
    # The thumbnail address used below.
    SMALL = 'https://is1-ssl.mzstatic.com/image/thumb/V/x/100x100bb.jpg'
    # The large forms.
    BIG = 'https://is1-ssl.mzstatic.com/image/thumb/V/x/3000x3000bb.jpg'
    # The second form.
    SECOND = 'https://is1-ssl.mzstatic.com/image/thumb/V/x/2000x2000bb.jpg'

    # Scenario: the first large form answers. Expectation: its bytes and one request.
    def test_large_picture_used(self):
        # Large address answers.
        picture = jpeg_of(3000, 3000)
        # Opener.
        opener = FakeOpener({self.BIG: picture})
        # Fetch.
        extension, image, note = library.catalog_artwork_full(self.SMALL, opener=opener)
        # The large picture.
        self.assertEqual((extension, image, note), ('.jpg', picture, None))
        # One request.
        self.assertEqual(opener.asked, [self.BIG])

    # Scenario: the first form fails and the second answers. Expectation: the second is used, the thumbnail is never asked for.
    def test_next_form_is_tried_and_the_thumbnail_never(self):
        # Only the second answers.
        opener = FakeOpener({self.SECOND: jpeg_of(2000, 2000), self.SMALL: jpeg_of(100, 100)})
        # Fetch.
        _, image, _ = library.catalog_artwork_full(self.SMALL, opener=opener)
        # The 2000 picture.
        self.assertEqual(library.picture_size(image), (2000, 2000))
        # The thumbnail address was never requested.
        self.assertNotIn(self.SMALL, opener.asked)

    # Scenario: every large form fails. Expectation: ValueError with a plain sentence, and no request for the thumbnail.
    def test_no_fallback_to_the_small_picture(self):
        # Only the thumbnail exists.
        opener = FakeOpener({self.SMALL: jpeg_of(100, 100)})
        # No picture, a plain reason.
        with self.assertRaisesRegex(ValueError, 'no picture was used from this source'):
            # Fetch.
            library.catalog_artwork_full(self.SMALL, opener=opener)
        # Never asked for.
        self.assertNotIn(self.SMALL, opener.asked)

    # Scenario: a large address answers with a 100 pixel picture. Expectation: refused as a thumbnail.
    def test_a_tiny_answer_is_a_thumbnail_and_refused(self):
        # Every form answers with 100x100.
        opener = FakeOpener({self.BIG: jpeg_of(100, 100)})
        # Refused with the word.
        with self.assertRaisesRegex(ValueError, 'thumbnail'):
            # Fetch.
            library.catalog_artwork_full(self.SMALL, opener=opener)

    # Scenario: an answer that is not a picture falls through to the next form.
    def test_not_a_picture_moves_on(self):
        # First is HTML, second is good.
        opener = FakeOpener({self.BIG: b'<html>', self.SECOND: jpeg_of(2000, 2000)})
        # Fetch.
        _, image, _ = library.catalog_artwork_full(self.SMALL, opener=opener)
        # The second.
        self.assertEqual(library.picture_size(image), (2000, 2000))


# Protects the names, the replace-on-new-lookup rule and the undo for season pictures in a flat package.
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

    # An earlier manifest of this title that lists the name and says it replaced it: a listing alone is not proof (D-619).
    def ours(self, name, episode=12):
        (self.out / f'Show S39E{episode:02d}.manifest.json').write_text(json.dumps({'media': f'Show S39E{episode:02d}.mp4', 'artwork': [name], 'replaced_artwork': [name]}))

    # Stages one episode with a poster and a season poster, then publishes it flat. Returns the notes and the manifest.
    def publish(self, episode, season_bytes=None, fail_media=False, replace=()):
        # Default season picture: 1000x1000.
        season_bytes = season_bytes or jpeg_of(1000, 1000)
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
            library.publish_flat_package(stage, self.out, name, media, note=notes.append, replace_roles=replace)
        # The failure case is checked by the caller.
        except RuntimeError:
            # Nothing to return.
            return notes, None
        # Read the manifest as this run made it (the staged copy holds the final names). It is published as the plain manifest.json only when
        # the folder has none of another title's (D-553), so a second episode in the folder is read from its staging folder.
        return notes, json.loads((stage / 'manifest.json').read_text())

    # Scenario: the season picture and the poster both have their bare names (D-553).
    def test_season_picture_has_bare_name(self):
        # Publish one episode.
        _, manifest = self.publish(12)
        # Bare season name and bare poster name.
        self.assertTrue((self.out / 'season39-poster.jpg').is_file())
        # The episode's own poster has the video's name in front (D-616).
        self.assertTrue((self.out / 'Show S39E12-poster.jpg').is_file())
        # No prefixed season file.
        self.assertFalse((self.out / 'Show S39E12-season39-poster.jpg').exists())
        # The manifest lists the names used.
        self.assertEqual(manifest['artwork'], ['Show S39E12-poster.jpg', 'season39-poster.jpg'])

    # Scenario: no new lookup (no replace roles). Expectation: the existing season picture stays untouched and the notes say so.
    def test_without_a_lookup_nothing_is_replaced(self):
        # First episode writes it.
        first = jpeg_of(1000, 1000)
        # Publish.
        self.publish(11, first)
        # Second episode brings a bigger picture but did no lookup.
        notes, manifest = self.publish(12, jpeg_of(2000, 2000))
        # The first one stays.
        self.assertEqual((self.out / 'season39-poster.jpg').read_bytes(), first)
        # The notes say so.
        self.assertTrue(any('season39-poster.jpg' in line and 'Kept' in line for line in notes))
        # The manifest says so.
        self.assertEqual(manifest['kept_existing_artwork'], ['season39-poster.jpg'])

    # Scenario: a new lookup fetched the season picture. Expectation: it replaces the earlier file, in the manifest and notes.
    def test_a_new_lookup_replaces_the_earlier_season_picture(self):
        # An earlier small picture.
        self.publish(11, jpeg_of(100, 100))
        # A new lookup with a bigger one.
        new = jpeg_of(3000, 3000)
        # Publish.
        notes, manifest = self.publish(12, new, replace={'season39-poster'})
        # Replaced.
        self.assertEqual((self.out / 'season39-poster.jpg').read_bytes(), new)
        # Said in the manifest.
        self.assertEqual(manifest['replaced_artwork'], ['season39-poster.jpg'])
        # And in the notes.
        self.assertTrue(any('Replaced' in line and 'season39-poster.jpg' in line for line in notes))
        # No temporary files left.
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.endswith('.new')], [])

    # Scenario: the earlier picture has more pixels. Expectation: it is kept and the notes say so.
    def test_a_larger_earlier_picture_is_kept(self):
        # An earlier big picture.
        big = jpeg_of(3000, 3000)
        # Publish.
        self.publish(11, big)
        # A new lookup with a smaller one.
        notes, manifest = self.publish(12, jpeg_of(500, 500), replace={'season39-poster'})
        # The big one stays.
        self.assertEqual((self.out / 'season39-poster.jpg').read_bytes(), big)
        # Said.
        self.assertEqual(manifest['kept_larger_artwork'], ['season39-poster.jpg'])
        # In the notes too.
        self.assertTrue(any('more pixels' in line for line in notes))

    # Scenario: a replacement is made and a later step fails. Expectation: the previous file is restored whole.
    def test_undo_restores_the_replaced_picture(self):
        # An earlier picture.
        old = jpeg_of(100, 100)
        # Publish.
        self.publish(11, old)
        # A new lookup that then fails at the media step.
        self.publish(12, jpeg_of(3000, 3000), fail_media=True, replace={'season39-poster'})
        # The old picture is back.
        self.assertEqual((self.out / 'season39-poster.jpg').read_bytes(), old)
        # The first episode's own poster is still there, untouched.
        self.assertEqual((self.out / 'Show S39E11-poster.jpg').read_bytes(), JPEG)
        # No temporary files.
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.endswith('.new')], [])

    # Scenario: a failure after this run wrote the season picture. Expectation: it is removed again, since this run wrote it.
    def test_undo_removes_a_season_picture_this_run_wrote(self):
        # First run fails.
        self.publish(11, fail_media=True)
        # Nothing is left.
        self.assertFalse((self.out / 'season39-poster.jpg').exists())

    # Scenario: an earlier run left a misnamed prefixed season picture, listed in that media's manifest. Expectation: not deleted, named as no longer used.
    def test_old_misnamed_picture_is_named_but_never_deleted(self):
        # The misnamed leftover.
        (self.out / 'Show S39E12-season39-poster.jpg').write_bytes(b'old')
        # The earlier manifest naming it.
        (self.out / 'Show S39E12.manifest.json').write_text(json.dumps({'artwork': ['Show S39E12-season39-poster.jpg']}))
        # Notes.
        notes = []
        # Stage by hand, since the manifest exists.
        stage = Path(tempfile.mkdtemp(dir=self.base))
        # Media.
        (stage / 'Show S39E12.mp4').write_bytes(b'x')
        # Season picture.
        (stage / 'season39-poster.jpg').write_bytes(jpeg_of(1000, 1000))
        # Manifest.
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['season39-poster.jpg'], 'nfo_aliases': []}))
        # A new lookup was done: the app's own earlier manifest is replaced too.
        library.publish_flat_package(stage, self.out, 'Show S39E12.mp4', None, note=notes.append, replace_roles={'season39-poster'})
        # The leftover is untouched.
        self.assertEqual((self.out / 'Show S39E12-season39-poster.jpg').read_bytes(), b'old')
        # It is named as no longer used.
        self.assertTrue(any('No longer used' in line and 'Show S39E12-season39-poster.jpg' in line for line in notes), notes)
        # The new manifest says so too.
        saved = json.loads((stage / 'manifest.json').read_text())
        # Listed.
        self.assertEqual(saved['unused_old_artwork'], ['Show S39E12-season39-poster.jpg'])

    # Scenario: an old poster.png is in the folder and the new lookup writes a .jpg poster, with no Trash available. Expectation: the old png is untouched and named as no longer used.
    def test_old_picture_of_a_different_type_is_named_when_there_is_no_trash(self):
        # The old picture of another file type, with the name this run's poster will get.
        (self.out / 'Show S39E12-poster.png').write_bytes(PNG)
        self.ours('Show S39E12-poster.png')
        # Publish with a new lookup for the poster role.
        notes, manifest = self.publish(12, replace={'poster'})
        # The new jpg poster is written.
        self.assertEqual((self.out / 'Show S39E12-poster.jpg').read_bytes(), JPEG)
        # The old png is exactly as it was.
        self.assertEqual((self.out / 'Show S39E12-poster.png').read_bytes(), PNG)
        # The Run Log names it as no longer used.
        self.assertTrue(any('No longer used' in line and 'Show S39E12-poster.png' in line for line in notes), notes)
        # The manifest lists it too.
        self.assertEqual(manifest['unused_old_artwork'], ['Show S39E12-poster.png'])

    # Stage a package with a new poster.jpg by hand and publish it with a Trash that is given.
    def publish_with_trash(self, trash):
        # Notes.
        notes = []
        # Stage.
        stage = Path(tempfile.mkdtemp(dir=self.base))
        # Media.
        (stage / 'Show S39E12.mp4').write_bytes(b'x')
        # The new poster.
        (stage / 'poster.jpg').write_bytes(JPEG)
        # Manifest.
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['poster.jpg'], 'nfo_aliases': []}))
        # Publish with a new lookup for the poster role.
        library.publish_flat_package(stage, self.out, 'Show S39E12.mp4', None, note=notes.append, replace_roles={'poster'}, trash=trash)
        # What was said.
        return notes

    # Scenario (D-417): old poster.png, new poster.jpg, a Trash is available. Expectation: only the old png goes to the Trash, the new jpg stays, other files are untouched.
    def test_old_picture_of_a_different_type_goes_to_the_trash(self):
        # The old picture, a neighbour of another role and an unrelated file.
        (self.out / 'Show S39E12-poster.png').write_bytes(PNG)
        self.ours('Show S39E12-poster.png')
        (self.out / 'fanart.png').write_bytes(b'fan')
        (self.out / 'other.png').write_bytes(b'other')
        # A pretend Trash that records and removes what it is given.
        sent = []
        def trash(path):
            sent.append((path.name, path.read_bytes()))
            path.unlink()
        notes = self.publish_with_trash(trash)
        # Only the old png was given to the Trash.
        self.assertIn(('Show S39E12-poster.png', PNG), sent)
        self.assertFalse((self.out / 'Show S39E12-poster.png').exists())
        # The new poster is there, and no other role's picture or unrelated file was touched.
        self.assertEqual((self.out / 'Show S39E12-poster.jpg').read_bytes(), JPEG)
        self.assertEqual((self.out / 'fanart.png').read_bytes(), b'fan')
        self.assertEqual((self.out / 'other.png').read_bytes(), b'other')
        self.assertEqual([name for name, _ in sent if name.endswith('.png')], ['Show S39E12-poster.png'])
        # The Run Log says so, and does not say "you can delete it" for it.
        self.assertTrue(any('Moved the old picture to the Trash' in line and 'Show S39E12-poster.png' in line for line in notes), notes)
        self.assertFalse(any(line.startswith('No longer used') and 'Show S39E12-poster.png' in line for line in notes), notes)

    # Scenario (#581): one run stages a poster in two file types and the folder already holds an old poster.png. Expectation: the new png
    # is a name this run publishes, so it is never treated as an old twin and never sent to the Trash.
    def test_a_picture_published_by_this_run_is_never_trashed(self):
        (self.out / 'Show S39E12-poster.png').write_bytes(b'old')
        self.ours('Show S39E12-poster.png')
        stage = Path(tempfile.mkdtemp(dir=self.base))
        (stage / 'Show S39E12.mp4').write_bytes(b'x')
        (stage / 'poster.jpg').write_bytes(JPEG)
        (stage / 'Show S39E12-poster.png').write_bytes(PNG)
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['poster.jpg', 'Show S39E12-poster.png'], 'nfo_aliases': []}))
        sent = []
        library.publish_flat_package(stage, self.out, 'Show S39E12.mp4', None, note=lambda line: None, replace_roles={'poster', 'Show S39E12-poster'}, trash=sent.append)
        # The swapped-out old png may go to the Trash from its holder folder, but nothing is taken from the published names.
        self.assertEqual([path for path in sent if path.parent == self.out], [])
        self.assertEqual((self.out / 'Show S39E12-poster.jpg').read_bytes(), JPEG)
        self.assertEqual((self.out / 'Show S39E12-poster.png').read_bytes(), PNG)

    # Scenario (#581 point 4): the old picture is removed by someone else between the look and the Trash step. Expectation: nothing is
    # sent to the Trash and the Run Log says it was left alone.
    def test_an_old_picture_that_vanishes_is_named_in_the_log(self):
        old = self.out / 'Show S39E12-poster.png'
        old.write_bytes(PNG)
        self.ours('Show S39E12-poster.png')
        stage = Path(tempfile.mkdtemp(dir=self.base))
        (stage / 'Show S39E12.mp4').write_bytes(b'x')
        (stage / 'poster.jpg').write_bytes(JPEG)
        (stage / 'manifest.json').write_text(json.dumps({'artwork': ['poster.jpg'], 'nfo_aliases': []}))
        notes, sent = [], []
        # The media step runs before the Trash step; it removes the old picture.
        library.publish_flat_package(stage, self.out, 'Show S39E12.mp4', lambda media: old.unlink(), note=notes.append, replace_roles={'poster'}, trash=sent.append)
        self.assertEqual([path.name for path in sent if path.name.endswith('.png')], [])
        self.assertTrue(any('Left the old picture alone' in line and 'Show S39E12-poster.png' in line for line in notes), notes)

    # Scenario (D-417): the Trash refuses. Expectation: the old png stays exactly as it was and the Run Log says it was kept; the publish still works.
    def test_a_refusing_trash_keeps_the_old_picture(self):
        # The old picture.
        (self.out / 'Show S39E12-poster.png').write_bytes(PNG)
        self.ours('Show S39E12-poster.png')
        # A Trash that always refuses.
        def refuse(path):
            raise OSError('no trash here')
        notes = self.publish_with_trash(refuse)
        # Kept untouched, and the new one is in place.
        self.assertEqual((self.out / 'Show S39E12-poster.png').read_bytes(), PNG)
        self.assertEqual((self.out / 'Show S39E12-poster.jpg').read_bytes(), JPEG)
        # The Run Log says it was kept.
        self.assertTrue(any('Could not move the old picture to the Trash' in line and 'Show S39E12-poster.png' in line for line in notes), notes)

    # Scenario (D-417): a symbolic link with the old picture's name. Expectation: it is not given to the Trash.
    def test_a_link_is_never_sent_to_the_trash(self):
        # A target outside the folder and a link to it with the old name.
        target = self.base / 'elsewhere.png'
        target.write_bytes(PNG)
        (self.out / 'Show S39E12-poster.png').symlink_to(target)
        sent = []
        self.publish_with_trash(sent.append)
        # Nothing was given to the Trash.
        self.assertEqual([path.name for path in sent if path.name.endswith('.png')], [])
        self.assertTrue((self.out / 'Show S39E12-poster.png').is_symlink())

    # Scenario: the same old png but no new lookup. Expectation: nothing is said about it.
    def test_no_lookup_no_different_type_note(self):
        # The old picture.
        (self.out / 'Show S39E12-poster.png').write_bytes(PNG)
        # Publish without a lookup.
        notes, manifest = self.publish(12)
        # Still untouched.
        self.assertEqual((self.out / 'Show S39E12-poster.png').read_bytes(), PNG)
        # Not named.
        self.assertFalse(any('No longer used' in line for line in notes), notes)

    # Scenario (D-616): a picture of another type that no manifest of this title lists is never sent to the Trash.
    def test_an_unlisted_picture_of_another_type_is_never_trashed(self):
        (self.out / 'Show S39E12-poster.png').write_bytes(PNG)
        sent = []
        self.publish_with_trash(sent.append)
        self.assertEqual(sent, [])
        self.assertEqual((self.out / 'Show S39E12-poster.png').read_bytes(), PNG)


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
        # Each picture, under the name it has beside the video (the wide poster is the episode's picture), is identical to what was given.
        stem = 'The Show s39e12'
        given = {f'{stem}-thumb.jpg': jpg, f'{stem}.jpg': jpg, f'{stem}-fanart.jpg': jpg, f'{stem}-landscape.png': png,
                 f'{stem}-clearlogo.png': png, 'season39-poster.jpg': jpg, 'folder.jpg': jpg}
        for name, data in given.items():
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
