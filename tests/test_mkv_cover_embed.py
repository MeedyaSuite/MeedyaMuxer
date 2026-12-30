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
# mock replaces one function for one test.
from unittest import mock

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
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
        self.assertEqual((packaged.parent / f'{packaged.stem}-poster.jpg').read_bytes(), self.large)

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


    # Scenario (#560 item 11): mkvpropedit fails during the swap. A failure means a half-edited package is published or the original is touched.
    def test_mkvpropedit_failing_during_the_swap_publishes_nothing_and_leaves_the_original(self):
        # The file already holds a small cover, so the run is a real swap.
        self.give_cover(self.small)
        # The bytes of the original before anything is done.
        before = self.source.read_bytes()
        # A stand-in for mkvpropedit that always fails.
        broken = self.folder / 'broken-mkvpropedit'
        # A shell script that prints a complaint and exits with status 2.
        broken.write_text('#!/bin/sh\necho nope >&2\nexit 2\n')
        # Make it runnable.
        broken.chmod(0o755)
        # The real tools, with the editor swapped for the broken one.
        real = worker.matroska_package_tools()
        # The record read from the file.
        record = worker.library.from_embedded(self.source, worker.probe, real[1])
        # The package must refuse with a plain error.
        with self.assertRaises(RuntimeError):
            # Write it.
            worker.library.package(self.source, self.folder / 'package', record, worker.probe, {'poster.jpg': self.large},
                                   matroska_tools=(str(broken), real[1], real[2]), note=self.notes.append)
        # Nothing was published.
        self.assertFalse((self.folder / 'package').exists())
        # The original is byte for byte as it was.
        self.assertEqual(self.source.read_bytes(), before)

    # Scenario (#560 item 11): a swap that also dropped a non-cover attachment must still be reported as a loss. A failure means the cover
    # exemption hides the loss of a font or any other attached file.
    def test_a_non_cover_attachment_removed_in_a_swap_is_still_reported(self):
        # The file holds a cover and a font.
        self.give_cover(self.small)
        # A stand-in font file.
        font = self.folder / 'held-font.ttf'
        # Some bytes.
        font.write_bytes(b'not really a font' * 20)
        # Attach it.
        fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', self.source, '--attachment-name', 'font.ttf',
                     '--attachment-mime-type', 'application/x-truetype-font', '--add-attachment', font)
        # The tagged copy: a clone of the source where the cover is swapped AND the font is deleted.
        target = self.folder / 'copy.mkv'
        # Copy the bytes.
        target.write_bytes(self.source.read_bytes())
        # The picture to attach.
        large = self.folder / 'large.jpg'
        # Write the large picture to a file.
        large.write_bytes(self.large)
        # Delete both old attachments by name, then add the large cover.
        fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', target, '--delete-attachment', 'name:cover.jpg',
                     '--delete-attachment', 'name:font.ttf', '--attachment-name', 'cover.jpg',
                     '--attachment-mime-type', 'image/jpeg', '--add-attachment', large)
        # The comparison with the cover names exempt.
        lost = worker.library._matroska_edit_losses(self.source, target, worker.probe(self.source), {}, {}, set(), False,
                                                    cover_names={'cover.jpg', 'cover.png'})
        # The font is named; the swapped cover is not.
        self.assertTrue(any('font.ttf' in line for line in lost), lost)
        self.assertFalse(any('cover.jpg' in line for line in lost), lost)

    # Scenario (#560 item 2): the new cover is read back. A failure means a swap that did not really attach the picture passes.
    def test_the_new_cover_is_read_back_after_the_swap(self):
        # The real tools.
        tools = worker.matroska_package_tools()
        # A record for the file.
        record = worker.library.from_embedded(self.source, worker.probe, tools[1])
        # A copy to edit.
        target = self.folder / 'copy.mkv'
        # Same bytes.
        target.write_bytes(self.source.read_bytes())
        # The attachment bytes read back differ from the picture given (as if mkvpropedit had attached something else).
        with mock.patch.object(matroska_details, 'attachment_data', return_value=[b'something else']):
            # The write must refuse with a plain sentence.
            with self.assertRaises(ValueError) as caught:
                # Write.
                worker.library.write_matroska(target, record, self.folder, tools, resolution=worker.library.dimensions(worker.probe(target)),
                                              cover=self.large, cover_replaced=[])
        # The sentence says the cover was not found.
        self.assertIn('cover picture was not found', str(caught.exception))

    # Scenario (#560 item 4): the picture step fails with something other than a refusal. A failure means an MKV package that used to work now fails.
    def test_an_unexpected_failure_of_the_picture_step_does_not_stop_an_mkv_package(self):
        # The picture step breaks with an error that is not a refusal.
        with mock.patch.object(worker.library, 'embedded_cover', side_effect=OSError('scratch folder full')):
            # Package.
            packaged = self.package()
        # The package exists, without an embedded cover.
        self.assertEqual(attachments(packaged), {})
        # The sidecar poster is still saved beside the file.
        self.assertEqual((packaged.parent / f'{packaged.stem}-poster.jpg').read_bytes(), self.large)
        # The Run Log says the poster was not put inside the file.
        self.assertTrue(any('not put inside the file' in line for line in self.notes), self.notes)

    # Scenario (#560 item 3): the wording must not say the original is untouched in a way that is false for Replace. A failure means the old wording is back.
    def test_the_swap_line_does_not_say_the_original_is_not_changed(self):
        # The file has a cover.
        self.give_cover(self.small)
        # Package.
        self.package()
        # No line says the original "is not changed".
        self.assertFalse(any('original file is not changed' in line for line in self.notes), self.notes)

    # Scenario (#560 item 5): the metadata editor's saves do not swap an MKV's own cover for a poster found beside the file. A failure means D-381 is widened.
    def test_embed_mkv_cover_false_leaves_the_files_own_cover(self):
        # The file has a cover.
        self.give_cover(self.small)
        # The tools and the record.
        tools = worker.matroska_package_tools()
        # The record.
        record = worker.library.from_embedded(self.source, worker.probe, tools[1])
        # Where the package goes.
        output = self.folder / 'package'
        # Package without the embed, as the editor does for a poster beside the source.
        worker.library.package(self.source, output, record, worker.probe, {'poster.jpg': self.large}, matroska_tools=tools,
                               note=self.notes.append, embed_mkv_cover=False)
        # The file's own cover is still there, unchanged.
        self.assertEqual(attachments(output / self.source.name), {'cover.jpg': self.small})
        # The poster is still saved as a sidecar.
        self.assertEqual((output / f'{self.source.stem}-poster.jpg').read_bytes(), self.large)

    # Scenario (#560 item 1): the worker's check for a real swap. A failure means a loss could be hidden when no swap happened.
    def test_mkv_holds_new_cover_is_true_only_with_a_cover_attachment(self):
        # The plain source has no cover.
        self.assertFalse(worker.mkv_holds_new_cover(self.source))
        # A packaged file with the swapped cover has one.
        self.assertTrue(worker.mkv_holds_new_cover(self.package()))


# Protects #560 item 1: a cover loss is hidden only when the swap happened. No media tools are needed.
class CoverLossVisibilityTests(unittest.TestCase):
    # Run keep_recording_details with a fake source and output and return the losses it asked to agree to.
    def losses(self, swapped):
        # The losses the checker would report.
        names = ['cover picture 1', 'device']
        # The list agree_to_losses receives.
        got = []
        # Replace each outside call with a fake.
        with mock.patch.object(worker.recording_details, 'checked', return_value=True), \
                mock.patch.object(worker.recording_details, 'restore'), \
                mock.patch.object(worker.recording_details, 'lost', return_value=list(names)), \
                mock.patch.object(worker.recording_details, 'cover_names', return_value=({'cover picture 1'}, 1)), \
                mock.patch.object(worker, 'covers_held_as_attachments', return_value=set()), \
                mock.patch.object(worker, 'mkv_holds_new_cover', return_value=swapped), \
                mock.patch.object(worker, 'agree_to_losses', side_effect=lambda lost, report, advice: got.extend(lost)):
            # Run it for an MKV output with a poster.
            worker.keep_recording_details(Path('a.mp4'), Path('a.mkv'), lambda _: None, cover=b'poster')
        # What it asked about.
        return got

    # Scenario: the swap happened. A failure means the cover loss is shown for a cover that was replaced on purpose.
    def test_the_cover_loss_is_hidden_when_the_swap_happened(self):
        # Only the device is left.
        self.assertEqual(self.losses(True), ['device'])

    # Scenario: the swap did not happen. A failure means a real loss of the source's covers is hidden.
    def test_the_cover_loss_stays_when_the_swap_did_not_happen(self):
        # Both stay.
        self.assertEqual(self.losses(False), ['cover picture 1', 'device'])


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # Start the standard runner.
    unittest.main()
