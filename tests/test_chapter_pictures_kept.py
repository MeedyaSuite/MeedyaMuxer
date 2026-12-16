# Chapter pictures already in a file are kept byte for byte: PNG pictures and pictures over 2 MB (review problems 2 and 3).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated clips and pictures only; real FFmpeg and MKVToolNix. The Trash is a folder. Nothing is played."""
# hashlib computes SHA-256 hashes to compare picture bytes.
import hashlib
# Path builds file paths.
from pathlib import Path
# subprocess runs ffmpeg to make test pictures.
import subprocess
# sys extends the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker functions for reading and checking chapters.
import chapter_files
# Fixture helpers (flat MP4 maker, clip maker).
import chapter_fixtures as fx
# Writes MP4 chapter tracks and pictures directly.
import chapter_mp4
# The picture store and PNG signature.
import chapter_pictures as pictures
# Chapter save helpers (intended_rows builds the chapter rows for a format).
import chapter_save
# The Saver helper: saves into a scratch Trash and reads results back.
import chapter_saving as saving
# Reads and writes MP3 chapter tags.
import chapter_sound
# Reads MP4 atoms (mp4_movie_index).
import library_metadata as library
# Shared media fixtures (FFMPEG path and a command runner).
import media_fixtures as media
# Low-level MP4 table helpers (sample tables, text samples).
import mp4_edits

# Three chapters as (start ms, end ms, title).
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


# Makes a one-frame picture with ffmpeg from a lavfi source description and returns its bytes.
# Input: folder, file name (the extension picks the format), source pieces, optional JPEG quality (lower is better).
def ffmpeg_picture(folder, filename, *source, quality=None):
    # Where the picture goes.
    path = Path(folder) / filename
    # Add -q:v only when a quality was given.
    extra = ['-q:v', str(quality)] if quality else []
    # Run ffmpeg: lavfi input, one frame, optional quality, output file; check=True raises on failure.
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', *source, '-frames:v', '1',
                    *extra, str(path)], check=True)
    # The raw picture bytes.
    return path.read_bytes()


# Returns the SHA-256 of some bytes as hex text, to compare pictures without printing them.
def sha(data):
    # Hex digest of the data.
    return hashlib.sha256(data).hexdigest()


# Protects the rule that chapter pictures already in a file are kept byte for byte: PNG pictures (review problem 2) and pictures over 2 MB
# (review problem 3, Apple chapter art is 3000x3000) must survive a rename of a chapter. A failure means a save re-encodes or drops a person's pictures.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class KeptPictures(unittest.TestCase):
    # Makes a scratch folder, a base clip, three JPEGs, three PNGs and one picture over 2 MB for all tests.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own folder.
        cls.number = 0
        # A six-second MP4 clip.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Three different JPEGs: a test pattern with the hue turned by 0, 90 and 180 degrees.
        cls.jpegs = [ffmpeg_picture(cls.root, f'p{i}.jpg', f'testsrc=s=320x180:r=1,hue=h={i * 90}', quality=3)
                     for i in range(3)]
        # Three PNGs: red, green and blue.
        cls.pngs = [ffmpeg_picture(cls.root, f'p{i}.png', f'color=c={colour}:s=320x180')
                    for i, colour in enumerate(('red', 'green', 'blue'))]
        # A picture over 2 MB (Apple's chapter art is 3000 by 3000): noise does not compress.
        # Make that picture with ffmpeg: grey with noise (-q:v 2 for high quality).
        cls.big = ffmpeg_picture(cls.root, 'big.jpg', 'color=c=gray:s=2000x2000,noise=alls=100:allf=t+u', quality=2)

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter.
        KeptPictures.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Returns the chapter pictures (raw bytes) stored inside an MP4-family file, read straight from its atoms.
    def held(self, path):
        # Open for binary reading; the with-statement closes it.
        with open(path, 'rb') as file:
            # Find the movie (moov) atom; only the third value is needed.
            _, _, movie = library.mp4_movie_index(file)
            # The pictures held by the chapter track.
            return chapter_files.mp4_chapter_pictures(file, movie)

    # Returns the four-letter code of the sample entry (the format name, such as "jpeg" or "png ") of the hidden picture track.
    def sample_entry(self, path):
        # Open for binary reading; the with-statement closes it.
        with open(path, 'rb') as file:
            # Find the movie atom.
            _, _, movie = library.mp4_movie_index(file)
            # Plan the tracks; "images" lists the picture tracks and "tracks" holds their atom data.
            _, images, _, tracks = chapter_mp4.plan_all(movie)
            # In the stsd (sample description) box, bytes 12 to 16 hold the sample entry format.
            return mp4_edits._table(tracks[images[0]])[b'stsd'][12:16]

    # Makes a MOV whose hidden picture track holds real PNG pictures.
    # Output: (path, list of the exact bytes written for each picture).
    def png_movie(self):
        """A MOV whose hidden picture track holds real PNG pictures (a `png ` track), made without this app's writer."""
        # A flat MOV with three chapters.
        path = chapter_files_flat(self.folder, self.base)
        # Save three JPEG chapter pictures first, so a picture track exists with room for each.
        self.saver.save(path, lambda d: [c.__setitem__('picture', pictures.store(self.saver.pictures, self.jpegs[n], 'file'))
                                         for n, c in enumerate(d['editions'][0]['chapters'])])
        # The bytes written over each JPEG sample.
        padded = []
        # Open for binary reading and writing in place.
        with open(path, 'r+b') as file:
            # Find the movie atom.
            _, _, movie = library.mp4_movie_index(file)
            # Plan the tracks.
            _, images, _, tracks = chapter_mp4.plan_all(movie)
            # Each picture sample: its file offset and size.
            for number, (_, _, offset, size, _) in enumerate(mp4_edits.text_samples(tracks[images[0]])):
                # Overwrite the JPEG with a PNG padded with zero bytes to the same size.
                data = self.pngs[number] + bytes(size - len(self.pngs[number]))   # bytes after IEND are ignored
                # Go to the start of the sample.
                file.seek(offset)
                # Write the padded PNG.
                file.write(data)
                # Remember what was written.
                padded.append(data)
        # The whole file as bytes.
        raw = path.read_bytes()
        # Find the sample entry: the format code 'jpeg' followed by the reserved zero bytes and data reference index 1.
        at = raw.find(b'jpeg\x00\x00\x00\x00\x00\x00\x00\x01')
        # It must be found.
        self.assertGreater(at, 0)
        # Open for in-place writing again.
        with open(path, 'r+b') as file:
            # Go to the format code.
            file.seek(at)
            # Change the code from "jpeg" to "png " (with a trailing space) so readers treat the samples as PNG.
            file.write(b'png ')
        # The change took effect.
        self.assertEqual(self.sample_entry(path), b'png ')
        # Hand back the file and the PNG bytes.
        return path, padded

    # PNG pictures -------------------------------------------------------------------------------------------
    # Scenario: a file whose picture track holds PNGs is read, then one chapter is renamed and saved.
    # A failure means PNG pictures are not read, or the save re-encodes or drops them.
    def test_png_chapter_pictures_are_read_shown_and_kept_byte_for_byte_when_a_chapter_is_renamed(self):
        # Build the PNG-pictured file.
        path, padded = self.png_movie()
        # Read the chapter document.
        document = self.saver.read(path)[0]
        # The picture description of each chapter.
        found = [c.get('picture') for c in document['editions'][0]['chapters']]
        # Every chapter has a picture.
        self.assertTrue(all(found), 'a PNG picture track is read as no pictures')
        # All three are PNG.
        self.assertEqual([p['format'] for p in found], ['png'] * 3)
        # Each is 320x180.
        self.assertEqual([(p['width'], p['height']) for p in found], [(320, 180)] * 3)

        # An edit that renames chapter 2.
        def rename(doc):
            # Set the new name.
            doc['editions'][0]['chapters'][1]['names'][0]['name'] = 'Renamed'
        # Save the rename.
        self.saver.save(path, rename)
        # The pictures in the file are byte-for-byte what was written.
        self.assertEqual([sha(d) for d in self.held(path)], [sha(d) for d in padded])
        # The picture track is still PNG.
        self.assertEqual(self.sample_entry(path), b'png ')
        # The rename was saved.
        self.assertEqual(self.saver.read(path)[0]['editions'][0]['chapters'][1]['names'][0]['name'], 'Renamed')

    # Scenario: the person gives chapter 1 a JPEG in a file whose other pictures are PNG; the check and then the save run.
    # A failure means the check refuses or misreports, the other two PNGs are changed, or chapter 1 is not made PNG.
    def test_a_jpeg_picture_beside_png_ones_is_made_png_and_the_check_says_so_before_saving(self):
        # Superseded: this was a refusal. A JPEG the person chose is now made PNG (see test_chapter_pictures_audio_formats).
        # Build the PNG-pictured file.
        path, padded = self.png_movie()

        # An edit that gives chapter 1 a JPEG picture.
        def mixed(doc):
            # Store the JPEG and attach it to chapter 1.
            doc['editions'][0]['chapters'][0]['picture'] = pictures.store(self.saver.pictures, self.jpegs[0], 'file')
        # Read the document (info is not used).
        document, info = self.saver.read(path)
        # Apply the edit to the copy used for the check.
        mixed(document)
        # Ask the worker check what a save would do.
        result = chapter_files.check_job({'source': str(path), 'document': document, 'pictureFolder': str(self.saver.pictures)},
                                         self.saver.tools)
        # No mixed-format problem is reported.
        self.assertNotIn('picture-formats-mixed', [p['code'] for p in result['problems']])
        # The check has no errors.
        self.assertFalse(result['hasErrors'])
        # A note says the JPEG will be made PNG.
        self.assertTrue(any('made PNG' in note for note in result['notes']), result['notes'])
        # Do the save.
        self.saver.save(path, mixed)
        # The pictures now in the file.
        got = self.held(path)
        # Chapters 2 and 3 are byte-for-byte unchanged.
        self.assertEqual([sha(d) for d in got[1:]], [sha(d) for d in padded[1:]])
        # Chapter 1 is now a PNG (it starts with the 8-byte PNG signature).
        self.assertTrue(got[0][:8] == pictures.PNG_SIGNATURE)

    # Pictures over 2 MB ---------------------------------------------------------------------------------------
    # Scenario: write a 2 MB+ picture (and two normal ones) into an MP4 and a MOV, read them, rename a chapter, save.
    # A failure means a large picture is read as no picture, or is dropped or changed by the save.
    def test_a_chapter_picture_over_2_mb_in_an_mp4_family_file_survives_a_rename(self):
        # The test picture really is over the size cap for new pictures.
        self.assertGreater(len(self.big), pictures.MAX_BYTES)
        # Both MP4-family extensions.
        for extension in ('mp4', 'mov'):
            # subTest labels a failure with the extension.
            with self.subTest(extension=extension):
                # A flat file with three chapters.
                path = chapter_files_flat(self.folder, self.base, f'big.{extension}')
                # Read the document.
                document = self.saver.read(path)[0]
                # Build the chapter rows and languages as a save would.
                rows, languages = chapter_save.intended_rows(document, extension)
                # Write the chapters with the big picture as chapter 1 and the JPEGs for chapters 2 and 3 (the None values are options this test does not use).
                chapter_mp4.write_chapters(path, rows, languages, None, None, None, [self.big, self.jpegs[1], self.jpegs[2]])
                # The big picture is in the file unchanged.
                self.assertEqual(sha(self.held(path)[0]), sha(self.big))
                # Read it the way the app does.
                shown = self.saver.read(path)[0]['editions'][0]['chapters']
                # The big picture is shown (not skipped for its size).
                self.assertIsNotNone(shown[0].get('picture'), 'a picture over 2 MB is read as no picture')

                # An edit that renames chapter 3.
                def rename(doc):
                    # Set the new name.
                    doc['editions'][0]['chapters'][2]['names'][0]['name'] = 'Renamed'
                # Save the rename.
                self.saver.save(path, rename)
                # All three pictures are unchanged.
                self.assertEqual([sha(d) for d in self.held(path)], [sha(self.big), sha(self.jpegs[1]), sha(self.jpegs[2])])

    # Scenario: the same for an MP3, where chapter pictures live in ID3 tag frames; chapter 2 has no picture.
    # A failure means a large picture is lost or changed, or the picture-less chapter gets one.
    def test_a_chapter_picture_over_2_mb_in_an_mp3_survives_a_rename(self):
        # The MP3 to be written.
        path = self.folder / 'big.mp3'
        # An ffmetadata file that carries the three chapters into a seed MP3.
        listing = self.folder / 'seed.ffmeta'
        # Write the header and one [CHAPTER] block per chapter.
        listing.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in THREE))
        # Make a 4-second seed MP3 with the chapters and an ID3 version 2.3 tag.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-i', listing, '-map',
                  '0:a', '-map_chapters', '1', '-c:a', 'libmp3lame', '-id3v2_version', '3', self.folder / 'seed.mp3')
        # Chapter rows with times in nanoseconds (milliseconds times one million) and plain titles.
        rows = [(s * 1_000_000, e * 1_000_000, t) for s, e, t in THREE]
        # Write the final MP3 from the seed with the chapters and pictures: the big one, none, and a JPEG (the None values are options this test does not use).
        chapter_sound.write_mp3(self.folder / 'seed.mp3', path, rows, None, None, [self.big, None, self.jpegs[2]])
        # Read it the way the app does.
        shown = self.saver.read(path)[0]['editions'][0]['chapters']
        # The big picture is shown.
        self.assertIsNotNone(shown[0].get('picture'), 'a picture over 2 MB is read as no picture')

        # An edit that renames chapter 2.
        def rename(doc):
            # Set the new name.
            doc['editions'][0]['chapters'][1]['names'][0]['name'] = 'Renamed'
        # Save the rename.
        self.saver.save(path, rename)
        # Read the chapters straight from the tag.
        found = chapter_sound.read_chapters(chapter_sound.tag_head(path))
        # The pictures are the big one, none, and the third JPEG, unchanged.
        self.assertEqual([sha(i['picture']) if i['picture'] else None for i in found],
                         [sha(self.big), None, sha(self.jpegs[2])])


# Makes a flat MP4-family file with the three chapters. Input: folder, base clip, file name (default flat.mov).
def chapter_files_flat(folder, base, name='flat.mov'):
    # Delegate to the shared fixture.
    return fx.flat_mp4(folder, name, THREE, source=base)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
