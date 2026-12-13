# Check that an MKV library package carries the large catalog poster as its cover picture, and swaps one it already had (D-376, D-381, #556).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real tiny MKV made by FFmpeg and MKVToolNix; each test writes a real library package and reads the cover back."""
# hashlib gives SHA-256 so picture bytes can be compared.
import hashlib
# Path handles file locations portably.
from pathlib import Path
# sys lets us extend the import path.
import sys
# tempfile makes scratch folders that clean themselves up.
import tempfile
# unittest is the standard test framework.
import unittest

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make the tests folder importable for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Reader for the Matroska structure (tracks, attachments).
import matroska_details
# Test fixtures: tool paths and the run() helper.
import matroska_fixtures as fixtures
# The worker module (probe and the MKVToolNix tools).
import remux_helper as worker


# Make a tiny JPEG of one colour and size with FFmpeg; returns its bytes.
def picture(folder, name, size, colour):
    """A real JPEG of the given size ('WxH') and colour."""
    # Where the picture goes.
    path = folder / name
    # One frame of a flat colour, written as a JPEG.
    fixtures.run(fixtures.TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s={size}',
                 '-frames:v', '1', path)
    # The bytes, which are what the tests compare.
    return path.read_bytes()


# Every attachment of a file as {name: bytes}.
def attachments(path):
    """The file's attached files by name."""
    # The structure of the file.
    document = matroska_details.read(path)
    # Names in the same order as the data.
    names = [matroska_details.get(entry, 'FileName') for _, entry in document[matroska_details.ATTACHMENTS]]
    # Pair each name with its bytes.
    return dict(zip(names, matroska_details.attachment_data(path)))


# Protects D-376 and D-381: an MKV gets the large poster as cover.jpg, and an old cover is swapped and reported. Skipped without
# FFmpeg and MKVToolNix. A failure means the MKV keeps no cover, keeps the old one, or refuses the swap as a "loss".
@unittest.skipIf(fixtures.MISSING or not fixtures.has_encoder('libvpx-vp9'), 'FFmpeg, MKVToolNix or VP9 is missing')
# Test class: library packages of a tiny MKV.
class MkvCoverEmbedTests(unittest.TestCase):
    # Scratch folder, a tiny MKV and two pictures of different sizes.
    def setUp(self):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup.
        self.addCleanup(folder.cleanup)
        # Its path.
        self.folder = Path(folder.name)
        # A small and a large picture (the large one is the catalog poster).
        self.small = picture(self.folder, 'small.jpg', '64x96', 'red')
        # The large poster.
        self.large = picture(self.folder, 'large.jpg', '400x600', 'blue')
        # A one second video with no sound.
        self.source = self.folder / 'film.mkv'
        # Write it with FFmpeg.
        fixtures.run(fixtures.TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x90:rate=10:duration=1',
                     '-c:v', 'libvpx-vp9', self.source)
        # The lines the package reported.
        self.notes = []

    # Add a cover picture to the source before the test, the way another program would have.
    def give_cover(self, data, name='cover.jpg'):
        # The picture as a file with the wanted name.
        held = self.folder / ('held-' + name)
        # Write it.
        held.write_bytes(data)
        # Attach it with MKVToolNix.
        fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', self.source, '--attachment-name', name,
                     '--attachment-mime-type', 'image/jpeg', '--add-attachment', held)

    # Write a library package of the source with the large poster and return the packaged file.
    def package(self, art=None):
        # The tools packaging needs.
        tools = worker.matroska_package_tools()
        # The record read from the file.
        record = worker.library.from_embedded(self.source, worker.probe, tools[1])
        # The output folder.
        output = self.folder / 'package'
        # Write the package; note collects the Run Log lines.
        worker.library.package(self.source, output, record, worker.probe, {'poster.jpg': self.large} if art is None else art,
                               matroska_tools=tools, note=self.notes.append)
        # The tagged file inside it.
        return output / self.source.name

    # Scenario: the MKV has no cover. A failure means the large poster is not embedded.
    def test_no_cover_means_the_large_poster_is_added(self):
        # Package.
        packaged = self.package()
        # One attachment named cover.jpg, byte for byte the large poster.
        self.assertEqual(attachments(packaged), {'cover.jpg': self.large})
        # The Run Log says it was added.
        self.assertTrue(any('added' in line and 'cover picture' in line for line in self.notes), self.notes)
        # The sidecar poster is still written beside it.
        self.assertEqual((packaged.parent / 'poster.jpg').read_bytes(), self.large)

    # Scenario: the MKV already holds a small cover. A failure means the old one is kept, both are kept, or the swap is refused.
    def test_an_existing_cover_is_swapped_and_reported(self):
        # The file already has a small cover.
        self.give_cover(self.small)
        # Package.
        packaged = self.package()
        # Only the large poster is there now.
        self.assertEqual(attachments(packaged), {'cover.jpg': self.large})
        # The Run Log says, in plain words, that the old cover was replaced.
        self.assertTrue(any('already had a cover picture' in line and 'replaced' in line for line in self.notes), self.notes)
        # The original file still holds the old cover, untouched.
        self.assertEqual(attachments(self.source), {'cover.jpg': self.small})

    # Scenario: a landscape cover stays. A failure means the swap deletes more than the cover.
    def test_other_attachments_are_kept(self):
        # An old cover and a landscape cover.
        self.give_cover(self.small)
        # The landscape cover is a different picture.
        self.give_cover(self.small, 'cover_land.jpg')
        # Package.
        packaged = self.package()
        # The new large cover plus the untouched landscape one.
        self.assertEqual(attachments(packaged), {'cover.jpg': self.large, 'cover_land.jpg': self.small})

    # Scenario: no poster is given. A failure means a file's own cover is deleted for nothing.
    def test_without_a_poster_the_cover_is_left_alone(self):
        # The file has a cover.
        self.give_cover(self.small)
        # Package with no artwork at all.
        packaged = self.package(art={})
        # Unchanged.
        self.assertEqual(attachments(packaged), {'cover.jpg': self.small})
        # Nothing was said about covers.
        self.assertEqual(self.notes, [])

    # Scenario: the picture bytes must be the large poster. A failure means a re-encoded or small copy was embedded.
    def test_the_embedded_picture_is_the_large_one(self):
        # Package.
        packaged = self.package()
        # Hash of what is inside the file against the poster.
        self.assertEqual(hashlib.sha256(attachments(packaged)['cover.jpg']).hexdigest(), hashlib.sha256(self.large).hexdigest())


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # Start the standard runner.
    unittest.main()
