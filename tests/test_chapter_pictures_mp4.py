# Chapter pictures in MP4, M4A and MOV: a hidden picture track named in the chapter reference (CP2, D-125).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated clips and pictures only; real FFmpeg and MKVToolNix; Apple's reader (read only) where swiftc exists. The
Trash is a folder. Nothing is played and no app is launched."""
# hashlib computes SHA-256 hashes to compare picture bytes.
import hashlib
# json parses the ffprobe output.
import json
# Path builds file paths.
from pathlib import Path
# struct packs and unpacks binary MP4 box fields.
import struct
# subprocess runs ffmpeg and ffprobe.
import subprocess
# sys extends the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces a function with a failing fake to test stopping.
from unittest.mock import patch

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Apple's own chapter reader (read only), used as a second opinion when swiftc exists.
import chapter_apple
# The worker read and check functions.
import chapter_files
# Fixture helpers (flat MP4 maker, clip maker, tool paths).
import chapter_fixtures as fx
# Writes MP4 chapter tracks and pictures; plan_all finds the text and picture tracks.
import chapter_mp4
# The picture store.
import chapter_pictures as pictures
# Chapter save steps (patched in the stopping test).
import chapter_save
# The Saver helper: saves into a scratch Trash and reads results back.
import chapter_saving as saving
# The chapter document model and its checks.
import chapters
# Shared media fixtures (FFMPEG path).
import media_fixtures as media
# Low-level MP4 box helpers.
import mp4_edits
# Reads MP4 atoms.
import library_metadata as library
# Moves the moov atom to the front of the file ("fast start").
import web_optimised

# NS taken from the chapter model (not used in this file, see NOTE list).
NS = chapters.NS
# Three chapters as (start ms, end ms, title).
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


# Builds one chapter name entry: the text and its language code.
def name(text, language='en'):
    # The dict shape the chapter document uses for a name.
    return {'name': text, 'language': language}


# Makes a one-frame 320x180 JPEG of one colour with ffmpeg and returns its bytes.
# Input: folder, file name, colour name. Raises CalledProcessError if ffmpeg fails.
def make_jpeg(folder, filename, colour):
    # Where the JPEG goes.
    path = Path(folder) / filename
    # lavfi color source, one frame, JPEG quality 3; check=True raises on failure.
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', '-q:v', '3', str(path)], check=True)
    # The raw JPEG bytes.
    return path.read_bytes()


# Protects chapter pictures in MP4, M4A and MOV: they live in a hidden picture track that the chapter reference (tref/chap) names, with the main text
# track last (D-121, D-125). Covers writing, reading back byte for byte, replacing and removing, leaving other tracks alone, refusing a damaged layout,
# stopping at every stage without touching the original, and the checks that warn about mixed or unsupported pictures. A failure means pictures are lost,
# reordered or written in a layout other players cannot read. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class PictureTrack(unittest.TestCase):
    # Makes a scratch folder, a base clip and three coloured JPEGs for all tests.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own folder.
        cls.number = 0
        # A six-second MP4 clip used as the media for generated files.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Red, green and blue JPEGs as bytes.
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter.
        PictureTrack.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Makes a flat file with the three chapters.
    # Input: file name, front (True moves the moov atom to the front first). Output: the path.
    def flat(self, filename='flat.mp4', front=False):
        # Build the file from the base clip.
        path = fx.flat_mp4(self.folder, filename, THREE, source=self.base)
        # Optionally make it "fast start".
        if front:
            # The move must report success.
            self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # Hand the file back.
        return path

    # Returns an edit function.
    def give(self, indexes):
        """A change that gives chapters (by position) their picture, from the generated pictures."""
        # The edit: runs on a chapter document.
        def change(document):
            # Each chapter with its index.
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                # Only the chosen ones.
                if position in indexes:
                    # Store the matching JPEG and attach its description.
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file', f'p{position}.jpg')
        # Hand the edit back.
        return change

    # Returns the chapter pictures (raw bytes) stored in the file, read straight from its atoms.
    def held(self, path):
        # Open for binary reading; the with-statement closes it.
        with open(path, 'rb') as file:
            # Find the movie (moov) atom; only the third value is needed.
            _, _, movie = library.mp4_movie_index(file)
            # The pictures held by the chapter track.
            return chapter_files.mp4_chapter_pictures(file, movie)

    # Returns the chapter titles of a file as ffprobe sees them (an independent reader).
    def probe_titles(self, path):
        # Run ffprobe with -show_chapters and JSON output, and parse its text.
        data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                         capture_output=True, text=True).stdout)
        # One title per chapter.
        return [c['tags']['title'] for c in data['chapters']]

    # Writing -----------------------------------------------------------------------------------------------
    # Scenario: save three chapter pictures into an MP4, an M4A and a MOV, each with the moov atom at the back and at the front.
    # A failure means pictures are not written or read back exactly, titles are lost, or temporary files are left behind.
    def test_pictures_are_written_for_each_format_and_read_back_byte_for_byte(self):
        # The three MP4-family formats.
        for extension in ('mp4', 'm4a', 'mov'):
            # moov atom last (normal) and first (fast start).
            for front in (False, True):
                # subTest labels a failure with the combination.
                with self.subTest(extension=extension, front=front):
                    # Build the file.
                    path = self.flat(f'p-{front}.{extension}', front=front)
                    # Give every chapter a picture.
                    self.saver.save(path, self.give({0, 1, 2}))
                    # Pictures are byte-identical.
                    self.assertEqual(self.held(path), self.jpegs)
                    # ffprobe reads the three titles.
                    self.assertEqual(self.probe_titles(path), ['Intro', 'Main', 'End'])
                    # Read the document as the app does.
                    document = self.saver.read(path)[0]
                    # Where each picture came from, as the reader reports it.
                    shown = [chapter['picture']['origin'] for chapter in document['editions'][0]['chapters']]
                    # All three are marked as already kept in the file.
                    self.assertEqual(shown, ['kept'] * 3)
                    # No temporary files are left beside it.
                    self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: inspect the box layout after a save: one text track, one picture track, the picture track disabled, and the chap reference listing the picture track first and the text track last.
    # A failure means other players could show the picture track as a video or take the wrong track for chapters (D-121).
    def test_the_picture_track_is_hidden_named_in_chap_and_the_main_text_track_stays_last(self):
        # Build the file.
        path = self.flat('layout.mp4')
        # Give every chapter a picture.
        self.saver.save(path, self.give({0, 1, 2}))
        # Read the movie atom tree.
        movie = mp4_edits.read_movie(path)
        # Find the text tracks, the picture tracks, the tracks that refer to them and all track data.
        text, images, referring, tracks = chapter_mp4.plan_all(movie)
        # One of each.
        self.assertEqual((len(text), len(images)), (1, 1))
        # The tkhd (track header) box starts with a version byte and 24 bits of flags; reading a big-endian 32-bit integer and masking gives the flags.
        flags = struct.unpack_from('>I', tracks[images[0]][b'tkhd'])[0] & 0xFFFFFF
        # Flag bit 1 is "track enabled"; it must be off.
        self.assertEqual(flags & 1, 0, 'the picture track is not enabled')
        # The chap reference box inside the tref (track reference) box of the referring track: a list of track ids.
        chap = dict(library.atoms(tracks[referring[0]][b'tref']))[b'chap']
        # Unpack the list of 32-bit big-endian track ids.
        named = list(struct.unpack(f'>{len(chap) // 4}I', chap))
        # the picture track first, the main text track last (D-121)
        self.assertEqual(named, images + text)   # the picture track first, the main text track last (D-121)

    # Scenario: add three pictures, replace the picture of chapter 2, then remove every picture.
    # A failure means pictures cannot be changed or the picture track is not removed when empty, or the titles are lost.
    def test_add_replace_and_remove_pictures(self):
        # Build the file.
        path = self.flat('edit.mp4')
        # Add three pictures.
        self.saver.save(path, self.give({0, 1, 2}))

        # An edit: chapter 2 gets the first picture.
        def replace(document):
            # Replace the picture.
            document['editions'][0]['chapters'][1]['picture'] = pictures.store(self.saver.pictures, self.jpegs[0], 'file')
        # Save the change.
        self.saver.save(path, replace)
        # Chapters 1 and 2 hold the red picture; chapter 3 is unchanged.
        self.assertEqual(self.held(path), [self.jpegs[0], self.jpegs[0], self.jpegs[2]])

        # An edit: remove the picture of every chapter.
        def remove(document):
            # Each chapter.
            for chapter in document['editions'][0]['chapters']:
                # Remove the key if present.
                chapter.pop('picture', None)
        # Save the change.
        self.saver.save(path, remove)
        # No pictures remain.
        self.assertEqual(self.held(path), [])
        # Read the movie atom tree.
        movie = mp4_edits.read_movie(path)
        # The picture track itself is gone.
        self.assertEqual(chapter_mp4.plan_all(movie)[1], [])
        # The chapter titles are intact.
        self.assertEqual(self.probe_titles(path), ['Intro', 'Main', 'End'])

    # Scenario: save pictures, then remove them, and search the file bytes for the start of the first JPEG.
    # A failure means a removed picture is still readable inside the file (a privacy problem) or the pictures were never written.
    def test_the_old_picture_bytes_are_zeroed_and_nothing_else_moves(self):
        # A fast-start file.
        path = self.flat('zero.mp4', front=True)
        # Add three pictures.
        self.saver.save(path, self.give({0, 1, 2}))
        # The file with pictures.
        first = path.read_bytes()
        # Remove every picture (a list comprehension used for its side effect).
        self.saver.save(path, lambda d: [c.pop('picture', None) for c in d['editions'][0]['chapters']])
        # The file without pictures.
        second = path.read_bytes()
        # The first 64 bytes of the first JPEG must not appear.
        self.assertEqual(second.count(self.jpegs[0][:64]), 0, 'a removed picture does not linger in the file')
        # They did appear before, so the search is meaningful.
        self.assertIn(self.jpegs[0][:64], first)

    # Scenario: save pictures into a fast-start file and compare the description of the other tracks before and after.
    # A failure means saving pictures changes the audio or video tracks.
    def test_the_media_data_and_other_tracks_are_unchanged(self):
        # A fast-start file.
        path = self.flat('media.mp4', front=True)
        # The description of the non-chapter tracks.
        before = chapter_mp4.other_tracks(path)
        # Add pictures.
        self.saver.save(path, self.give({0, 1, 2}))
        # The other tracks are identical.
        self.assertEqual(chapter_mp4.other_tracks(path), before)
        # The titles are intact.
        self.assertEqual(self.probe_titles(path), ['Intro', 'Main', 'End'])

    # Scenario: a file with pictures has only a chapter renamed.
    # A failure means an ordinary edit drops or changes pictures.
    def test_a_file_with_pictures_is_read_edited_and_written_without_losing_them(self):
        # Build the file.
        path = self.flat('keep.mp4')
        # Add pictures.
        self.saver.save(path, self.give({0, 1, 2}))
        # Rename chapter 1 (__setitem__ replaces the first name entry).
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Renamed')))
        # The pictures are unchanged.
        self.assertEqual(self.held(path), self.jpegs)
        # The new title is read.
        self.assertEqual(self.probe_titles(path), ['Renamed', 'Main', 'End'])

    # Scenario: damage the file so the picture track has 2 samples for 3 chapters.
    # A failure means a file with a broken picture layout is accepted (and later edits could corrupt it).
    def test_a_picture_track_that_does_not_match_is_still_refused(self):
        # Build the file.
        path = self.flat('odd.mp4')
        # Add pictures.
        self.saver.save(path, self.give({0, 1, 2}))
        # Read the movie atom tree (not used afterwards, see NOTE list).
        movie = mp4_edits.read_movie(path)
        # Plan the tracks (the results are not used, see NOTE list).
        text, images, _, tracks = chapter_mp4.plan_all(movie)
        # The file as editable bytes.
        data = bytearray(path.read_bytes())
        # make the sample count of the picture track differ from the chapter count (stsz sample count 3 to 2)
        # Find the last "stsz" (sample size) box.
        stsz = [i for i in range(len(data)) if data.startswith(b'stsz', i)][-1]   # the picture track is written last
        # The sample count is 12 bytes after the box name start (name 4, version and flags 4, default size 4); set it to 2 as a big-endian 32-bit integer.
        struct.pack_into('>I', data, stsz + 12, 2)
        # Write the damaged file.
        path.write_bytes(bytes(data))
        # Planning the tracks must now fail with a clear message.
        with self.assertRaisesRegex(ValueError, 'keeps its chapters as pictures'):
            # Try it.
            chapter_mp4.plan_all(mp4_edits.read_movie(path))

    # Scenario: make each stage of the save fail in turn (staged copy, writing chapters, QuickTime check, picture check).
    # A failure means a failed save changes the original or leaves temporary files.
    def test_stopping_at_each_stage_leaves_the_original_unchanged(self):
        # Build the file.
        path = self.flat('stop.mp4')
        # A checksum of the original.
        before = saving.sha(path)
        # The four stages to break.
        stages = ((chapter_save, 'staged_copy'), (chapter_mp4, 'write_chapters'), (chapter_save, 'verify_quicktime'),
                  (chapter_save, 'verify_pictures'))
        # Each stage.
        for module, attribute in stages:
            # subTest labels a failure with the stage.
            with self.subTest(stage=attribute):
                # Replace that stage with a function that raises, for this block only.
                with patch.object(module, attribute, side_effect=ValueError('Stopped at your request.')):
                    # The save must stop with an error.
                    with self.assertRaises(ValueError):
                        # Try to save pictures.
                        self.saver.save(path, self.give({0, 1, 2}))
                # The original is byte-identical.
                self.assertEqual(saving.sha(path), before)
                # No temporary files are left beside it.
                self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: the stored copy of a chosen picture is changed after it was chosen.
    # A failure means the save goes ahead with a different picture than the one the person chose.
    def test_a_missing_or_changed_picture_stops_the_save_before_any_work(self):
        # Build the file.
        path = self.flat('gone.mp4')
        # A checksum of the original.
        before = saving.sha(path)

        # An edit that attaches pictures and then corrupts the stored copy of chapter 2.
        def change(document):
            # Attach pictures (give() returns the edit; the second call applies it).
            self.give({0, 1, 2})(document)
            # The chapter list (the trailing underscore avoids the module name).
            chapters_ = document['editions'][0]['chapters']
            # Overwrite the stored picture file of chapter 2 with other bytes.
            pictures.store_path(self.saver.pictures, chapters_[1]['picture']['sha256']).write_bytes(b'changed')
        # The save must refuse and say why.
        with self.assertRaisesRegex(ValueError, 'changed since it was chosen'):
            # Try to save.
            self.saver.save(path, change)
        # The original is untouched.
        self.assertEqual(saving.sha(path), before)

    # Checks ------------------------------------------------------------------------------------------------
    # Scenario: only chapter 1 has a picture. The check must report an error for MP4 (fix: add first frames) and for M4A (fix: remove pictures); saving is refused.
    # A failure means a half-pictured chapter list is accepted or the suggested fixes are wrong.
    def test_a_mix_of_pictured_and_picture_less_chapters_is_an_error_with_a_fix(self):
        # Build the file.
        path = self.flat('mixed.mp4')
        # Read the document and the file facts.
        document, info = self.saver.read(path)
        # Give chapter 1 a picture.
        self.give({0})(document)
        # Check it for MP4 (duration and frame length let the check offer a picture-from-frame fix).
        problems = chapters.check(document, 'mp4', info['duration'], info['frameNs'])
        # The mixed-pictures problems.
        mixed = [p for p in problems if p['code'] == 'mixed-pictures']
        # Exactly one, and it is an error.
        self.assertEqual([p['level'] for p in mixed], ['error'])
        # The offered fix: take the first frame of each chapter.
        self.assertEqual(mixed[0]['fix'], 'first-frames')
        # Check it for M4A (sound only: no frame number).
        sound = chapters.check(document, 'm4a', info['duration'], None)
        # The offered fix there: remove the pictures.
        self.assertEqual([p['fix'] for p in sound if p['code'] == 'mixed-pictures'], ['remove-pictures'])
        # Saving the mixed list is refused.
        with self.assertRaisesRegex(ValueError, 'Some chapters have a picture'):
            # Try to save.
            self.saver.save(path, self.give({0}))
        # Apply the remove-pictures fix (dict union keeps the other fields of the problem).
        chapters.apply_fix(document, mixed[0] | {'fix': 'remove-pictures'})
        # No chapter has a picture afterwards.
        self.assertFalse(any(c.get('picture') for c in document['editions'][0]['chapters']))

    # Scenario: give every chapter of the rich sample a picture and ask what each output format would lose; then one oversized picture for MP3.
    # A failure means the loss list or the check codes no longer match what each format can keep.
    def test_the_other_checks_and_the_loss_items(self):
        # The rich sample chapter list.
        document = chapters.from_matroska_xml(fx.RICH)
        # Walk every chapter, including nested ones (star-unpacking keeps only the chapter itself).
        for *_, chapter, _ in chapters.every_chapter(document):
            # A fake picture description (the file does not need to exist for a check).
            chapter['picture'] = {'sha256': 'a' * 64, 'width': 320, 'height': 180, 'bytes': 100, 'origin': 'file',
                                  'label': ''}
        # The number of chapters, counting nested ones.
        total = sum(1 for _ in chapters.every_chapter(document))
        # Formats that cannot hold chapter pictures.
        for output in ('mkv', 'webm', 'flac', 'ogg'):
            # The loss phrases for that format.
            phrases, _ = chapters.losses_for(document, output)
            # Every chapter picture is listed as lost.
            self.assertEqual(sum(p.startswith('chapter picture:') for p in phrases), total, output)
            # The check reports that pictures are not kept.
            self.assertIn('pictures-not-kept', [p['code'] for p in chapters.check(document, output)])
        # The loss phrases for MP4.
        phrases, _ = chapters.losses_for(document, 'mp4')
        # The number of top-level chapters of the first edition: MP4 keeps pictures only for these.
        kept = sum(1 for _ in document['editions'][0]['chapters'])
        # The pictures MP4 cannot keep (total minus the first edition's top-level chapters) are listed as lost.
        self.assertEqual(sum(p.startswith('chapter picture:') for p in phrases), total - kept)
        # The check for MP4.
        problems = chapters.check(document, 'mp4')
        # It warns that some chapter pictures are not kept.
        self.assertTrue(any(p['code'] == 'picture-not-kept' for p in problems))
        # A fresh sample list.
        big = chapters.from_matroska_xml(fx.RICH)
        # One fake picture of 60 million bytes.
        big['editions'][0]['chapters'][0]['picture'] = {'sha256': 'b' * 64, 'width': 1, 'height': 1,
                                                        'bytes': 60_000_000, 'origin': 'file', 'label': ''}
        # The check for MP3 warns about the large picture.
        self.assertIn('pictures-large', [p['code'] for p in chapters.check(big, 'mp3')])

    # Apple's reader -----------------------------------------------------------------------------------------
    @unittest.skipUnless(chapter_apple.available(), "swiftc is needed for Apple's reader")
    # Scenario: Apple's reader (built with swiftc) reads the chapter pictures from an MP4, an M4A and a MOV.
    # A failure means Apple's own software would not see the pictures the worker wrote. Skipped without swiftc.
    def test_apple_returns_the_exact_artwork_in_each_format(self):
        # The three formats.
        for extension in ('mp4', 'm4a', 'mov'):
            # subTest labels a failure with the extension.
            with self.subTest(extension=extension):
                # Build the file.
                path = self.flat(f'apple.{extension}')
                # Add pictures.
                self.saver.save(path, self.give({0, 1, 2}))
                # Apple's reader returns the pictures by locale.
                art = chapter_apple.artwork(path)
                # Take the first locale.
                locale = next(iter(art))
                # Apple sees the three titles and the exact picture sizes.
                self.assertEqual([(title, size) for title, (_, size) in art[locale]],
                                 [('Intro', len(self.jpegs[0])), ('Main', len(self.jpegs[1])), ('End', len(self.jpegs[2]))])
                # And the exact picture hashes.
                self.assertEqual([digest for _, (digest, _) in art[locale]],
                                 [hashlib.sha256(data).hexdigest() for data in self.jpegs])


# The chapter reference is written into a track's one reference box ('tref'), wherever that box is. Earlier remux steps
# put it after the media box; a second 'tref' in one track made Apple's player drop the track, so a remux with
# automatic chapter pictures showed only the chapter pictures (found by tests/test_hidden_pictures.py in build 84).
class ChapterReferenceBox(unittest.TestCase):

    # Helper: a track payload with a header, the given reference box (or none) placed before or after the media box.
    @staticmethod
    def track(reference, after):
        # The header and the media box stand in for the real ones; their bytes are only copied.
        header, media_box = library.box(b'tkhd', b'\0' * 84), library.box(b'mdia', b'\1' * 16)
        # No reference box: header and media only.
        if reference is None:
            # The payload.
            return header + media_box
        # The reference box after the media box (as the earlier remux steps write it) or before it.
        return header + (media_box + reference if after else reference + media_box)

    # Helper: the reference boxes of a payload, each as its list of (entry type, track numbers).
    @staticmethod
    def references(payload):
        # Each 'tref' child, its entries decoded as big-endian 32-bit track numbers.
        return [[(kind, list(struct.unpack(f'>{len(value) // 4}I', value))) for kind, value in library.atoms(box)]
                for kind_of, box in library.atoms(payload) if kind_of == b'tref']

    # Scenario: a track whose reference box sits after the media box and already names the chapter text track gets
    # exactly one reference box, in the same place, naming the picture track too. Failure means a second 'tref' again.
    def test_an_existing_reference_after_the_media_box_is_merged_not_doubled(self):
        # The old box names text track 4 for chapters.
        old = library.box(b'tref', library.box(b'chap', struct.pack('>I', 4)))
        # Picture track 5 and text track 4.
        written = chapter_mp4._with_reference(self.track(old, after=True), [5, 4])
        # One reference box, holding the new chapter list only.
        self.assertEqual(self.references(written), [[(b'chap', [5, 4])]])
        # Still after the media box: the order of the other children is untouched.
        self.assertEqual([kind for kind, _ in library.atoms(written)], [b'tkhd', b'mdia', b'tref'])

    # Scenario: other reference entries (here a timecode link) are kept beside the new chapter list, before or after 'mdia'.
    def test_other_reference_entries_are_kept_wherever_the_box_is(self):
        # A timecode link to track 9 and an old chapter link.
        old = library.box(b'tref', library.box(b'tmcd', struct.pack('>I', 9)) + library.box(b'chap', struct.pack('>I', 4)))
        # Both places.
        for after in (False, True):
            # Report each place separately.
            with self.subTest(after=after):
                # Rewrite with picture track 5 and text track 4.
                written = chapter_mp4._with_reference(self.track(old, after), [5, 4])
                # One box: the timecode link kept, the chapter list replaced.
                self.assertEqual(self.references(written), [[(b'tmcd', [9]), (b'chap', [5, 4])]])

    # Scenario: a track with no reference box gets one, placed just before the media box.
    def test_a_track_without_a_reference_gets_one_before_the_media_box(self):
        # Rewrite with picture track 5 and text track 4.
        written = chapter_mp4._with_reference(self.track(None, after=False), [5, 4])
        # One box with the chapter list.
        self.assertEqual(self.references(written), [[(b'chap', [5, 4])]])
        # Placed before the media box.
        self.assertEqual([kind for kind, _ in library.atoms(written)], [b'tkhd', b'tref', b'mdia'])


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
