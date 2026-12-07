# Smaller faults of chapter pictures found in review: odd file names, big transparent pictures, left-behind folders,
# an oversized ID3 tag, and the message for 'fra'.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated files only; real FFmpeg, FFprobe and sips. Nothing is played. HOME and TMPDIR should be scratch folders."""
# glob lists files that match a pattern (used to find leftover temporary folders).
import glob
# Path builds file paths.
from pathlib import Path
# struct is imported but not used in this file (see NOTE list).
import struct
# subprocess runs ffmpeg to make test pictures.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders and gives the system temporary folder path.
import tempfile
# unittest is the test framework.
import unittest

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker functions for reading chapters and pictures.
import chapter_files
# Fixture helpers (flat MP4 maker, clip maker, tool paths).
import chapter_fixtures as fx
# The picture store and conversion code.
import chapter_pictures as pictures
# The Saver helper: saves into a scratch Trash and reads results back.
import chapter_saving as saving
# Reads and writes the ID3 tag of MP3 files.
import chapter_sound
# Parses and checks language tags.
import language_tags
# Shared media fixtures (FFMPEG path).
import media_fixtures as media
# The worker: remux and picture loss reporting.
import remux_helper as worker

# Three chapters as (start ms, end ms, title).
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


# Returns the set of temporary chapter-picture folders currently in the system temp folder.
# The worker names them meedya-chapter-pictures-*; a test compares the set before and after to prove none is left behind.
def left_behind():
    # glob.glob finds every matching path; set() makes before/after comparison easy.
    return set(glob.glob(str(Path(tempfile.gettempdir()) / 'meedya-chapter-pictures-*')))


# Protects a group of smaller faults found in review: file names that look like ffmpeg patterns, large transparent pictures,
# left-behind temporary folders, an oversized ID3 tag, and the message for a three-letter language code. Skipped without FFmpeg and MKVToolNix.
# A failure means one of those faults has come back.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SmallerFaults(unittest.TestCase):
    # Builds the picture helper and makes a scratch folder, a base clip and one red JPEG for all tests.
    @classmethod
    def setUpClass(cls):
        # Imported here because only this class needs it.
        import picture_fixtures
        # Compile (or find) the Swift helper that decodes pictures.
        picture_fixtures.helper()
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own folder.
        cls.number = 0
        # A six-second MP4 clip used as the media for generated files.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Where the red JPEG will be written.
        picture = cls.root / 'p.jpg'
        # Make a one-frame 320x180 red JPEG (quality 3); check=True raises if ffmpeg fails.
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=320x180',
                        '-frames:v', '1', '-q:v', '3', str(picture)], check=True)
        # Keep the JPEG bytes in memory.
        cls.jpeg = picture.read_bytes()

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter.
        SmallerFaults.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Makes a one-frame half-transparent white PNG with ffmpeg and returns its path.
    # Input: file name and size text.
    def transparent_png(self, name, size='64x64'):
        # Where the file goes.
        path = self.folder / name
        # White at 50 percent opacity in an RGBA format (with an alpha channel), one frame.
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c=white@0.5:s={size},format=rgba',
                        '-frames:v', '1', str(path)], check=True)
        # Hand the path back.
        return path

    # Scenario: a picture file named shot-%d.png, next to a different file named shot-1.png.
    # FFmpeg treats %d in a name as a sequence number, so a careless call would read shot-1.png (red) instead of the chosen file.
    # A failure means the wrong picture is read when a file name holds a percent sign.
    def test_a_picture_file_whose_name_holds_a_percent_d_is_read_as_one_picture(self):
        # The oddly named file.
        path = self.folder / 'shot-%d.png'
        # Fill it with the half-transparent white PNG.
        path.write_bytes(self.transparent_png('plain.png').read_bytes())   # FFmpeg would write a name like this as a sequence
        # Make the decoy shot-1.png: a red picture.
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x64', '-frames:v',
                        '1', str(self.folder / 'shot-1.png')], check=True)   # the file FFmpeg would take for shot-%d.png
        # Import the odd-named file (False means no video).
        picture = pictures.convert_image(path, self.folder / 'store', False, fx.TOOLS)
        # It has the size of the white picture.
        self.assertEqual((picture['width'], picture['height']), (64, 64))
        # Where the stored picture is written for inspection.
        shown = self.folder / 'shown.jpg'
        # Write the stored JPEG there.
        shown.write_bytes(pictures.load(self.folder / 'store', picture))
        # Mean grey level: decode, scale to one pixel, gray, raw byte on standard output.
        grey = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(shown), '-vf', 'scale=1:1,format=gray', '-f', 'rawvideo',
                               '-'], capture_output=True).stdout[0]
        self.assertGreater(grey, 100)   # the half-transparent white picture on black (about 128), not the red one (about 76)

    # Scenario: a 3000x200 half-transparent PNG is imported.
    # A failure means the picture is not limited to 2160 wide.
    def test_a_transparent_picture_is_scaled_while_it_is_decoded(self):
        # Make the wide transparent PNG.
        path = self.transparent_png('wide.png', '3000x200')
        # Import it (True means the file has video).
        picture = pictures.convert_image(path, self.folder / 'store', True, fx.TOOLS)
        self.assertEqual(picture['width'], 2160)   # D-129; and the picture helper scales while decoding, so no flatten-then-scale

    # Scenario: save pictures, read them back several ways and remux, then compare the temp folders before and after.
    # A failure means picture folders pile up in the temp folder, a read loses the pictures, or the remux drops them.
    def test_reading_chapters_leaves_no_temporary_picture_folder_behind(self):
        # The leftover folders that exist before the test.
        before = left_behind()
        # A flat MP4 with three chapters.
        path = fx.flat_mp4(self.folder, 'a.mp4', THREE, source=self.base)
        # Give every chapter the JPEG as its picture (a list comprehension used only for its side effect: __setitem__ sets the key).
        self.saver.save(path, lambda d: [c.__setitem__('picture', pictures.store(self.saver.pictures, self.jpeg, 'file'))
                                         for c in d['editions'][0]['chapters']])
        # Read the chapters without giving a picture folder: pictures are only described.
        document, notes = chapter_files.read_mp4(path)   # no folder given: described only
        # Every chapter has a picture description.
        self.assertTrue(all(c.get('picture') for c in document['editions'][0]['chapters']))
        # The loss list names the three pictures.
        self.assertEqual(len(worker.chapter_picture_losses(path)), 3)
        # Read it the way the app does (this may unpack pictures into a temporary folder).
        chapter_files.read_document(path, fx.TOOLS)
        # The remux target.
        out = self.folder / 'out.mov'
        # Remux to MOV; the worker carries the pictures using a folder of its own.
        worker.remux(path, out, lambda *a, **k: None)   # carries the pictures, with a folder of its own
        # Open for binary reading; the with-statement closes it.
        with open(out, 'rb') as file:
            # Imported here because only this test needs it.
            from library_metadata import mp4_movie_index
            # The remuxed file still holds three chapter pictures.
            self.assertEqual(len(chapter_files.mp4_chapter_pictures(file, mp4_movie_index(file)[2])), 3)
        # No new temporary folder remains (set difference must be empty).
        self.assertEqual(left_behind() - before, set())

    # Scenario: write only the 10-byte header of an ID3 tag that claims 260 MB.
    # A failure means the reader tries to load a huge tag into memory instead of refusing it.
    def test_an_id3_tag_over_256_mb_is_refused_before_it_is_read(self):
        # The test file.
        path = self.folder / 'huge.mp3'
        size = 260_000_000   # a version 2.4 size is 28 bits: 268 MB at most
        # ID3 sizes are "syncsafe": four bytes of 7 bits each, so the top bit of every byte is zero.
        syncsafe = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
        # The ID3 marker, version 2.4 (04 00), no flags, the size, and 100 bytes of padding (the real file is far smaller than the claimed size).
        path.write_bytes(b'ID3\x04\x00\x00' + syncsafe + b'\0' * 100)
        # The refusal names the 256 MB limit.
        with self.assertRaisesRegex(ValueError, '256 MB'):
            # Try to read the tag.
            chapter_sound.tag_head(path)

    # Scenario: parse "fra" (a three-letter code whose language has a two-letter tag) and "zzz" (not a language).
    # A failure means the person is not told which tag to use, or a made-up code is accepted.
    def test_a_three_letter_code_with_a_two_letter_tag_says_which_tag_to_use(self):
        # The message names the registered two-letter tag "fr".
        with self.assertRaisesRegex(ValueError, r'registered tag for this language is "fr"'):
            # Try it.
            language_tags.parse('fra')
        # An unknown code is refused with the registry named.
        with self.assertRaisesRegex(ValueError, 'not a language in the IANA registry'):
            # Try it.
            language_tags.parse('zzz')


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
