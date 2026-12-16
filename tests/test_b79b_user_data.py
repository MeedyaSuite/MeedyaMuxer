# Tests that the 3D whole copy keeps the other user data boxes (title, name, location, XTRA) and never doubles a damaged one (issues #482, #484 item 5).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Measured on this Mac (macOS 27) with generated two-view files carrying (c)nam, name, (c)xyz, XTRA, (c)cmt and an empty
'meta' in the movie's user data: MP4 to MP4 keeps all of them byte for byte except the empty 'meta'; MP4 to MOV drops the whole
user data; MOV to MP4 turns the title into 'titl' and the location into 'loci' and drops the rest. The put-back writes the
rest back byte for byte; the check refuses a copy that lacks any of them unless the person agreed. Real Apple keyed ('mdta')
metadata could not be measured without a real Apple file and is left to the recording-details code. Tests that need swiftc,
ffprobe or an MV-HEVC encoder are skipped with the reason."""
# struct builds the text boxes; sys changes the import path; tempfile makes scratch folders; unittest is the framework.
import struct
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

# The tests folder holds the fixtures module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
from two_view_fixtures import lib, ROOT  # noqa: E402
import two_view_copy  # noqa: E402
from test_two_view_copy import JobRunner, FFPROBE, PICTURES, tree  # noqa: E402
from test_b78b_chapters import TITLES, chpl_box  # noqa: E402


# A QuickTime text box payload: length, language, text.
def text(words):
    # The bytes.
    body = words.encode()
    # Length then a language code.
    return struct.pack('>HH', len(body), 0x15C7) + body


# The boxes written into the source's user data, as (type, payload).
BOXES = [(b'\xa9nam', text('A title')), (b'name', b'Plain name'), (b'\xa9xyz', text('+51.5-000.1/')),
         (b'XTRA', bytes(12) + b'abcdefgh'), (b'\xa9cmt', text('comment'))]


# The user data boxes of a file as (type, payload). Input: the path.
def boxes_of(path):
    # Readable user data boxes of the movie.
    return two_view_copy.user_data(two_view_copy.read_movie(path)[2])


# Protects the logic that needs no encoder: put-back, check, losses and the damaged-box rule on small hand-built files.
class UserDataLogicTests(unittest.TestCase):
    # A scratch folder per test.
    def setUp(self):
        # Created and removed with the test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep the path.
        self.folder = Path(folder.name)

    # Write a hand-built two-view file with the given user data payloads (raw bytes, one box each). Output: the path.
    def make(self, name, *payloads):
        # The path.
        path = self.folder / name
        # Write the bytes.
        path.write_bytes(tree())
        # Add each user data box.
        if payloads:
            # Append them to the movie index.
            fixtures.edit_index(path, lambda movie: [*movie, *((b'udta', payload) for payload in payloads)])
        # The path.
        return path

    # The good user data payload of the source: the boxes and a chapter list.
    def good(self):
        # Encoded boxes.
        return lib.encode_boxes(BOXES) + chpl_box(TITLES)

    # Scenario: the copy has no user data, or only some of it. The put-back writes the missing boxes byte for byte and the check passes. Failure means title, name, location or XTRA could vanish.
    def test_missing_boxes_are_put_back_byte_for_byte(self):
        # The source.
        source = self.make('s.mp4', self.good())
        # A copy with none, and a copy with some.
        for name, payloads in (('none.mp4', ()), ('some.mp4', (lib.encode_boxes(BOXES[:2]),))):
            # Name the copy in a failure.
            with self.subTest(copy=name):
                # Build it.
                copy = self.make(name, *payloads)
                # Without the put-back the check refuses, naming a box (chapters aside, which have their own check).
                with self.assertRaisesRegex(RuntimeError, "user data"):
                    # Check it as it is against a source with the same boxes and no chapters.
                    two_view_copy.verify_two_view_copy(self.make(f'nc_{name}', lib.encode_boxes(BOXES)), copy)
                # Put back.
                two_view_copy.carry_descriptions(source, copy)
                # Every wanted box is there, the same bytes.
                for pair in BOXES:
                    # Present.
                    self.assertIn(pair, boxes_of(copy))
                # Only one user data box exists.
                self.assertEqual(sum(1 for kind, _ in two_view_copy.read_movie(copy)[2] if kind == b'udta'), 1)
                # The check passes.
                two_view_copy.verify_two_view_copy(source, copy)

    # Scenario: the copy holds the title and location in the MP4 forms macOS converts to. They are not added a second time; a copy with a different title is refused. Failure means doubled titles or a changed title passing.
    def test_converted_title_and_location_are_accepted_and_not_doubled(self):
        # Source with the QuickTime title and location.
        source = self.make('s.mov', lib.encode_boxes(BOXES[:1] + BOXES[2:3]))
        # MP4 title: version/flags, packed language, text, zero byte. Location box with some bytes.
        converted = lib.encode_boxes([(b'titl', bytes(4) + b'\x15\xc7' + b'A title\x00'), (b'loci', bytes(20))])
        # The copy.
        copy = self.make('c.mp4', converted)
        # The check passes with no put-back.
        two_view_copy.verify_two_view_copy(source, copy)
        # The put-back adds nothing.
        two_view_copy.carry_descriptions(source, copy)
        # Still only the two converted boxes.
        self.assertEqual([kind for kind, _ in boxes_of(copy)], [b'titl', b'loci'])
        # A different title is refused.
        other = self.make('o.mp4', lib.encode_boxes([(b'titl', bytes(4) + b'\x15\xc7' + b'Other\x00'), (b'loci', bytes(20))]))
        # The check names the title.
        with self.assertRaisesRegex(RuntimeError, 'nam'):
            # Check.
            two_view_copy.verify_two_view_copy(source, other)

    # Scenario: the person agreed to leave a box out. The check then passes for exactly that name and no other. Failure means an agreed loss still stops the job, or an unagreed one passes.
    def test_an_agreed_loss_passes_and_only_that_one(self):
        # Source with name and XTRA.
        source = self.make('s.mp4', lib.encode_boxes(BOXES[1:2] + BOXES[3:4]))
        # The copy lost both.
        copy = self.make('c.mp4')
        # The names the job would put to the person.
        names = two_view_copy.user_data_losses(source, copy)
        # Both are named in plain words.
        self.assertEqual(names, ["the 'name' box in the user data", "the 'XTRA' box in the user data"])
        # Agreeing to both passes.
        two_view_copy.verify_two_view_copy(source, copy, names)
        # Agreeing to one is not enough.
        with self.assertRaisesRegex(RuntimeError, 'XTRA'):
            # Check.
            two_view_copy.verify_two_view_copy(source, copy, names[:1])

    # Scenario: padding, an empty 'meta' box and chapters are not treated as missing user data. Failure means spurious prompts.
    def test_padding_and_meta_are_not_named(self):
        # Source with padding and a meta box.
        source = self.make('s.mp4', lib.encode_boxes([(b'free', bytes(8)), (b'meta', bytes(8))]))
        # No names for a copy without them.
        self.assertEqual(two_view_copy.user_data_losses(source, self.make('c.mp4')), [])

    # Scenario (#484 item 5): the copy's only user data box is damaged. The put-back replaces it in place, so no second user data box appears, and the chapters and boxes are there. Failure means a reader that looks only at the first user data box could miss the chapters.
    def test_a_damaged_user_data_box_is_replaced_not_joined(self):
        # The source.
        source = self.make('s.mp4', self.good())
        # A copy whose only user data box is damaged.
        copy = self.make('c.mp4', b'\x00\x00\x00')
        # Put back.
        two_view_copy.carry_descriptions(source, copy)
        # Exactly one user data box.
        self.assertEqual(sum(1 for kind, _ in two_view_copy.read_movie(copy)[2] if kind == b'udta'), 1)
        # It is readable and holds the chapters and the boxes.
        self.assertIsNotNone(two_view_copy.chapter_box(two_view_copy.read_movie(copy)[2]))
        # The boxes are there.
        self.assertIn(BOXES[0], boxes_of(copy))
        # The check passes.
        two_view_copy.verify_two_view_copy(source, copy)

    # Scenario: a source whose own user data is damaged asks for nothing from the copy. Failure means files with stray bytes would be refused.
    def test_a_damaged_source_user_data_asks_for_nothing(self):
        # Damaged source.
        source = self.make('s.mp4', b'\x00\x00\x00')
        # Passes with an empty copy.
        two_view_copy.verify_two_view_copy(source, self.make('c.mp4'))


@unittest.skipUnless(fixtures.SWIFTC and FFPROBE, 'swiftc and ffprobe are needed')
# Protects the real job route: each container pairing keeps every box, with a measurement of what macOS alone does.
class UserDataJobTests(JobRunner):
    @classmethod
    # Runs once: builds the generator and the copier and makes one MP4 and one MOV source with the boxes.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # The generator (skips the class if it cannot be built).
        generator = fixtures.build_generator(cls.folder)
        # The copier, from this checkout's source.
        cls.helper = fixtures.build_swift(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift', cls.folder / 'AppleAudioCopy', True)
        # One source per container.
        cls.source = {}
        # Each container.
        for extension in ('mp4', 'mov'):
            # The generated two-view file.
            path = fixtures.make_two_view(generator, cls.folder / f'ud.{extension}', PICTURES)
            # Make it look like the owner's file.
            fixtures.like_owner_file(path)
            # Add the user data.
            fixtures.edit_index(path, lambda movie: [*movie, (b'udta', lib.encode_boxes(BOXES))])
            # Keep it.
            cls.source[extension] = path

    # Scenario: every pairing through the real job holds every source box (byte for byte, or the converted title and location for MOV to MP4), and the check passed. Failure means title, name, location or XTRA were lost while the job said verified.
    def test_every_pairing_keeps_the_boxes(self):
        # Pairings.
        for source, extension in (('mp4', 'mp4'), ('mp4', 'mov'), ('mov', 'mp4'), ('mov', 'mov')):
            # Name the pairing.
            with self.subTest(source=source, output=extension):
                # Run the job.
                output, printed, status = self.run_job(self.source[source], extension)
                # Saved.
                self.assertTrue(output.is_file(), printed[-800:])
                # Proven by the project's own check, with no agreed losses.
                two_view_copy.verify_two_view_copy(self.source[source], output)
                # The boxes macOS never converts are the same bytes.
                for pair in (BOXES[1], BOXES[3], BOXES[4]):
                    # Present.
                    self.assertIn(pair, boxes_of(output), printed[-800:])

    # Scenario: switch the put-back off. The job must save nothing for MP4 to MOV, where macOS drops all user data. Failure means a lost title could be saved as verified.
    def test_without_the_put_back_the_job_saves_nothing(self):
        # Replace both put-backs and the recording-details restore by nothing.
        with unittest.mock.patch.object(two_view_copy, 'carry_user_data', return_value=False), \
                unittest.mock.patch('recording_details.restore'):
            # MP4 to MOV.
            output, printed, status = self.run_job(self.source['mp4'], 'mov')
        # The job names the loss and nothing is saved (no agreement was given).
        self.assertFalse(output.exists(), printed[-800:])
        # The job reports a failure.
        self.assertNotEqual(status, 0, printed[-800:])


if __name__ == '__main__':
    unittest.main()
