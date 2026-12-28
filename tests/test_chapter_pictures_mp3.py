# Chapter pictures in MP3 (APIC in each CHAP frame), ID3v2.3 for them, and the long-name fault (CP3, D-127).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated files only; real FFmpeg; Apple's reader (read only) where swiftc exists. The Trash is a folder."""
# hashlib computes SHA-256 hashes to compare picture bytes.
import hashlib
# json parses the ffprobe output.
import json
# Path builds file paths.
from pathlib import Path
# struct.pack builds the binary ID3 frames for the hand-made tag.
import struct
# subprocess runs ffmpeg and ffprobe.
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
# Apple's own chapter reader (read only), used as a second opinion when swiftc exists.
import chapter_apple
# The worker check and read functions.
import chapter_files
# Fixture helpers (tool paths, HAVE_MKV).
import chapter_fixtures as fx
# The picture store.
import chapter_pictures as pictures
# Chapter save helpers (verify_mp3_pictures is patched in one test).
import chapter_save
# The Saver helper: saves into a scratch Trash and reads results back.
import chapter_saving as saving
# Reads and writes MP3 chapter tags (ID3).
import chapter_sound
# The chapter document model.
import chapters
# Shared media fixtures (FFMPEG path, version, command runner).
import media_fixtures as media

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


# Returns the chapter titles of a file as ffprobe sees them (the independent reader used as a second opinion).
# Input: path. Output: list of title strings.
def probe_chapters(path):
    # Run ffprobe with -show_chapters and JSON output, and parse its text.
    data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                     capture_output=True, text=True).stdout)
    # One title per chapter (None if a chapter has no title).
    return [c['tags'].get('title') for c in data['chapters']]


# Protects chapter pictures in MP3 files (an APIC picture frame inside each CHAP frame of the ID3 tag, D-127): pictures are written as version 2.3,
# a 2.4 tag is converted only when needed and with the lost frames listed, long names work, and a failed save leaves the original alone.
# A failure means pictures are lost, chapters become unreadable by FFmpeg or Apple's reader, or a tag is damaged. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class Mp3Pictures(unittest.TestCase):
    # Makes a scratch folder and three coloured JPEGs for all tests.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own folder.
        cls.number = 0
        # Red, green and blue JPEGs as bytes.
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter.
        Mp3Pictures.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Makes a 4-second MP3 with an artist, a date and an artist-sort name (the sort name is a version 2.4 only frame).
    # Input: file name, ID3 version (3 or 4), whether to add three chapters, extra ffmpeg tag arguments. Output: the path.
    def mp3(self, filename='sound.mp3', version=4, chaptered=True, extra_tags=()):
        """A generated MP3 with the given ID3 version, optional chapters, and an artist, a date and a sort name (a
        version 2.4 only frame)."""
        # Where the MP3 goes.
        path = self.folder / filename
        # An ffmetadata file that carries the three chapters in.
        listing = self.folder / 'seed.ffmeta'
        # Write the header and, when chaptered, one [CHAPTER] block per chapter; otherwise only the header.
        listing.write_text(';FFMETADATA1\n' + (''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in THREE) if chaptered else ''))
        # The tags to write (extra_tags may add more).
        tags = ['-metadata', 'artist=Test Artist', '-metadata', 'date=2020-05-01', '-metadata', 'artist-sort=Artist, Test',
                *extra_tags]
        # Run ffmpeg: a 4-second sine tone, the chapter file as input 1, map audio and chapters, libmp3lame, tags, and the chosen ID3 version.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-i', listing,
                  '-map', '0:a', '-map_chapters', '1', '-c:a', 'libmp3lame', *tags, '-id3v2_version', str(version), path)
        # Hand the file back.
        return path

    # Returns an edit function that gives the chapters at the given positions their picture (a JPEG from the test set).
    # Input: indexes of chapters that get pictures.
    def give(self, indexes=(0, 1, 2)):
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

    # Returns the ID3 version number (3 or 4) of the tag at the start of an MP3.
    def version_of(self, path):
        # read_tag returns (version, frames); [0] is the version.
        return chapter_sound.read_tag(chapter_sound.tag_head(path))[0]

    # Returns the SHA-256 of the picture of each chapter in an MP3 tag (None where a chapter has no picture).
    def art_digests(self, path):
        # Read the chapters from the tag.
        found = chapter_sound.read_chapters(chapter_sound.tag_head(path))
        # Hash each picture, or None when there is none.
        return [hashlib.sha256(item['picture']).hexdigest() if item['picture'] else None for item in found]

    # Pictures -----------------------------------------------------------------------------------------------
    # Scenario: an MP3 with no tag gets three chapters (a new edition) and three pictures.
    # A failure means pictures are written in a form FFmpeg or Apple cannot read, or are not marked as kept when read back.
    def test_pictures_in_a_file_with_no_tag_are_written_as_version_2_3_and_read_by_ffmpeg_and_apple(self):
        # Where the MP3 goes.
        path = self.folder / 'plain.mp3'
        # Make a 4-second MP3 with no ID3 tag and no ID3v1 tag.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame',
                  '-id3v2_version', '0', '-write_id3v1', '0', path)
        # Add one edition with three chapters (a lambda cannot hold statements, so "or" runs the picture edit after append returns None).
        self.saver.save(path, lambda d: d['editions'].append(chapters.new_edition(
            [chapters.new_chapter(s * 1_000_000, [name(t)]) for s, _, t in THREE], True)) or self.give()(d))
        # A new tag is written as version 2.3.
        self.assertEqual(self.version_of(path), 3)
        # FFmpeg reads the three titles.
        self.assertEqual(probe_chapters(path), ['Intro', 'Main', 'End'])
        # Each picture is byte-identical (same hash).
        self.assertEqual(self.art_digests(path), [hashlib.sha256(j).hexdigest() for j in self.jpegs])
        # Only when Apple's reader can be built.
        if chapter_apple.available():
            # Apple's reader returns pictures by locale.
            art = chapter_apple.artwork(path)
            # Take the first locale.
            locale = next(iter(art))
            # Apple sees the same three pictures.
            self.assertEqual([digest for _, (digest, _) in art[locale]], [hashlib.sha256(j).hexdigest() for j in self.jpegs])
        # Read the document as the app does.
        document = self.saver.read(path)[0]
        # Every picture is marked as already kept in the file.
        self.assertEqual([c['picture']['origin'] for c in document['editions'][0]['chapters']], ['kept'] * 3)

    # Scenario: an MP3 with a 2.3 tag gets pictures on chapters 1 and 3, then chapter 1 is replaced and chapter 3 loses its picture.
    # A failure means the version changes, or pictures are added, replaced or removed wrongly.
    def test_a_version_2_3_file_keeps_version_2_3_and_pictures_can_be_added_replaced_and_removed(self):
        # A 2.3 MP3 with chapters.
        path = self.mp3('v3.mp3', version=3)
        # It is version 2.3.
        self.assertEqual(self.version_of(path), 3)
        # Give chapters 1 and 3 pictures.
        self.saver.save(path, self.give({0, 2}))
        # Still version 2.3.
        self.assertEqual(self.version_of(path), 3)
        # Pictures on chapters 1 and 3 only.
        self.assertEqual([d is not None for d in self.art_digests(path)], [True, False, True])

        # An edit: chapter 1 gets the green picture, chapter 3 loses its picture.
        def replace(document):
            # Replace the picture of chapter 1.
            document['editions'][0]['chapters'][0]['picture'] = pictures.store(self.saver.pictures, self.jpegs[1], 'file')
            # Remove the picture key from chapter 3 (pop raises KeyError if absent, which proves it was there).
            document['editions'][0]['chapters'][2].pop('picture')
        # Save the change.
        self.saver.save(path, replace)
        # Chapter 1 has the green picture; the others have none.
        self.assertEqual(self.art_digests(path), [hashlib.sha256(self.jpegs[1]).hexdigest(), None, None])
        # The chapters are still readable.
        self.assertEqual(probe_chapters(path), ['Intro', 'Main', 'End'])

    # Scenario: a 2.4 MP3 with TDRC (date) and TSOP (sort name) frames gets pictures. Version 2.3 cannot hold TSOP, and TDRC must become TYER and TDAT.
    # A failure means the plan, the check and the save disagree, frames are lost without being listed, or chapters or pictures are lost.
    def test_a_version_2_4_tag_becomes_2_3_with_exact_frames_converted_and_the_rest_listed(self):
        # A 2.4 MP3 with chapters.
        path = self.mp3('v4.mp3', version=4)
        # The tag frames before the save, as (id, bytes) pairs.
        before = chapter_sound.read_tag(chapter_sound.tag_head(path))[1]
        # The set of frame ids.
        ids = {identifier for identifier, _ in before}
        # The 2.4 date frame is present.
        self.assertIn('TDRC', ids)
        # a frame that exists only in version 2.4
        self.assertIn('TSOP', ids)   # a frame that exists only in version 2.4
        # Read the document.
        document = self.saver.read(path)[0]
        # Attach pictures to every chapter (give() returns the edit; the second call applies it).
        self.give()(document)
        # The flat list of chapters.
        rows = chapters.plain_chapters(document)
        # Ask what a save would do to the tag, using dummy picture bytes.
        plan = chapter_sound.tag_plan(path, [(c['start'], c['end'], 'x') for c in rows], [b'p'] * 3)
        # Version 3, a conversion is needed, and only TSOP is lost.
        self.assertEqual((plan['version'], plan['convert'], plan['lost']), (3, True, ['TSOP']))
        # The check lists the left-out frame before the save, as a loss item
        # Ask the worker check.
        result = chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp3',
                                          'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)
        # The loss list names TSOP with the exact wording.
        self.assertEqual([i['id'] for i in result['losses'] if i['kind'] == 'tag-frames'],
                         ['tag frame: TSOP has no version 2.3 form and is left out'])
        # The agreed-loss list holds TSOP.
        self.assertEqual(result['tagLost'], ['TSOP'])
        # Save, agreeing to lose exactly TSOP.
        self.saver.save(path, self.give(), agreedTagLoss=result['tagLost'])
        # The tag is now version 2.3.
        self.assertEqual(self.version_of(path), 3)
        # The frame ids after the save.
        after = {identifier for identifier, _ in chapter_sound.read_tag(chapter_sound.tag_head(path))[1]}
        # The date became year and day frames, and the artist is kept (subset test).
        self.assertTrue({'TYER', 'TDAT', 'TPE1'} <= after)
        # The 2.4 date frame is gone.
        self.assertNotIn('TDRC', after)
        # The lost frame is gone.
        self.assertNotIn('TSOP', after)
        # The chapters are readable.
        self.assertEqual(probe_chapters(path), ['Intro', 'Main', 'End'])
        # All three pictures are there.
        self.assertEqual(len([d for d in self.art_digests(path) if d]), 3)

    # Scenario: only a chapter name changes in a 2.4 MP3.
    # A failure means a harmless edit converts the tag to 2.3 or changes other frames.
    def test_a_version_2_4_tag_whose_chapters_need_nothing_special_stays_2_4(self):
        # A 2.4 MP3 with chapters.
        path = self.mp3('stays.mp3', version=4)
        # The frame inventory before.
        before = chapter_sound.mp3_inventory(path)['frames']
        # Rename chapter 1 to a short name (__setitem__ replaces the first name entry).
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Short')))
        # The tag stays at version 2.4.
        self.assertEqual(self.version_of(path), 4)
        # The frames are exactly the same.
        self.assertEqual(chapter_sound.mp3_inventory(path)['frames'], before)

    # The long-name fault --------------------------------------------------------------------------------------
    # Scenario: a chapter name of 300 bytes (the 128-byte sub-frame fault of D-127) is saved into a 2.4 MP3 and read by both readers.
    # A failure means long names make a tag unreadable by chapter readers again.
    def test_a_300_byte_chapter_name_saves_and_reads_back_in_both_readers(self):
        # Fails on the code before D-127: a version 2.4 tag with a 128-byte sub-frame is read by no chapter reader, so
        # the save's own check refused it.
        # A 2.4 MP3 with chapters.
        path = self.mp3('long.mp3', version=4)
        # 10 characters plus 145 two-byte letters.
        long_name = 'Chapitres ' + 'é' * 145   # 300 bytes in UTF-8
        # Prove the length in UTF-8 bytes.
        self.assertEqual(len(long_name.encode()), 300)
        # Set chapter 2 to the long name, agreeing to lose TSOP (the tag must go to 2.3).
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][1]['names'].__setitem__(0, name(long_name)),
                        agreedTagLoss=['TSOP'])
        # The tag is version 2.3.
        self.assertEqual(self.version_of(path), 3)
        # FFmpeg reads the long name.
        self.assertEqual(probe_chapters(path), ['Intro', long_name, 'End'])
        # Only when Apple's reader can be built.
        if chapter_apple.available():
            # Apple's reader output.
            art = chapter_apple.artwork(path)
            # Apple reads the long name too.
            self.assertEqual([title for title, _ in art[next(iter(art))]], ['Intro', long_name, 'End'])
        # The worker reads it back unchanged.
        self.assertEqual(self.saver.read(path)[0]['editions'][0]['chapters'][1]['names'][0]['name'], long_name)

    # Scenario: build by hand a 2.4 tag whose CHAP frames hold a picture, put it in front of a plain MP3, read it and rename a chapter.
    # A failure means files made by other programs lose their pictures or chapters when saved.
    def test_a_version_2_4_file_with_big_chapter_frames_made_elsewhere_shows_its_chapters_and_pictures(self):
        # Built by hand: version 2.4 with a picture inside each CHAP frame, which FFmpeg cannot read.
        # Builds one ID3 2.4 frame: id, syncsafe size (7 bits per byte), two flag bytes, body.
        def frame(identifier, body):
            # The body length.
            size = len(body)
            # Four 7-bit groups, then flags 0 0, then the body.
            return identifier + bytes([(size >> 21) & 127, (size >> 14) & 127, (size >> 7) & 127, size & 127]) + b'\0\0' + body
        # All frames joined.
        frames = b''
        # Element ids (not used afterwards, see NOTE list).
        ids = []
        # One CHAP frame per chapter.
        for number, (start, end, title) in enumerate(THREE):
            # The element id text, for example chp0.
            element = b'chp%d' % number
            # Remember it.
            ids.append(element)
            # Two sub-frames: the title (encoding byte 3 = UTF-8, null ended) and the APIC picture (JPEG mime type, picture type 0, empty description, then the bytes).
            subs = frame(b'TIT2', b'\x03' + title.encode() + b'\0') + frame(b'APIC', b'\x00image/jpeg\0\x00\0' + self.jpegs[number])
            # CHAP body: element id, a null, then start, end and two 0xFFFFFFFF "unused offset" values as big-endian 32-bit integers, then the sub-frames.
            frames += frame(b'CHAP', element + b'\0' + struct.pack('>IIII', start, end, 0xFFFFFFFF, 0xFFFFFFFF) + subs)
        # The tag header: ID3, version 2.4.0, no flags, syncsafe total size; then the frames.
        tag = b'ID3\x04\x00\x00' + bytes([(len(frames) >> 21) & 127, (len(frames) >> 14) & 127, (len(frames) >> 7) & 127,
                                          len(frames) & 127]) + frames
        # A tag-less MP3 to put the tag in front of.
        sound = self.folder / 'sound.mp3'
        # Make a 4-second MP3 with no tags.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame',
                  '-id3v2_version', '0', '-write_id3v1', '0', sound)
        # The final file.
        path = self.folder / 'elsewhere.mp3'
        # Tag first, then the audio.
        path.write_bytes(tag + sound.read_bytes())
        # FFmpeg 9.0.x reads none of these version 2.4 chapter frames; 9.1 reads them (e828b52165, #362 group E). The
        # app reads them itself either way, which is what the lines below test.
        # Older FFmpeg reads none of these chapters, newer reads them; the app reads them either way.
        if (media.ffmpeg_version() or (9, 0)) < (9, 1):
            # Old FFmpeg: no chapters seen.
            self.assertEqual(probe_chapters(path), [], 'FFmpeg reads none of it')
        # Newer FFmpeg.
        else:
            # Either nothing or all three titles is acceptable.
            self.assertIn(probe_chapters(path), ([], ['Intro', 'Main', 'End']))
        # Read it with the app's own reader.
        document = self.saver.read(path)[0]
        # The three chapter names are read.
        self.assertEqual([c['names'][0]['name'] for c in document['editions'][0]['chapters']], ['Intro', 'Main', 'End'])
        # The three pictures are read byte-identically.
        self.assertEqual([c['picture']['sha256'] for c in document['editions'][0]['chapters']],
                         [hashlib.sha256(j).hexdigest() for j in self.jpegs])
        # Rename chapter 1.
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Renamed')))
        # converted: the pictures stay and readers can find them
        self.assertEqual(self.version_of(path), 3)   # converted: the pictures stay and readers can find them
        # Now FFmpeg reads the chapters too.
        self.assertEqual(probe_chapters(path), ['Renamed', 'Main', 'End'])
        # The pictures are unchanged.
        self.assertEqual(self.art_digests(path), [hashlib.sha256(j).hexdigest() for j in self.jpegs])

    # Scenario: decode names in the four ID3 text encodings (Latin-1, UTF-16 with byte order mark, UTF-16 big-endian, UTF-8).
    # A failure means names with accents are garbled when read from a tag.
    def test_text_encodings_of_names_are_read(self):
        # Builds an ID3 frame with a plain 32-bit size (not used by this test, see NOTE list).
        def frame(identifier, body):
            # Id, big-endian 32-bit size, flags, body.
            return identifier + struct.pack('>I', len(body)) + b'\0\0' + body
        # Encoding byte -> text bytes: 0 Latin-1, 1 UTF-16 with byte-order mark FF FE, 2 UTF-16 big-endian, 3 UTF-8.
        names = {0: 'Plain'.encode('latin-1'), 1: b'\xff\xfe' + 'Ünï'.encode('utf-16-le'), 2: 'Ünï'.encode('utf-16-be'),
                 3: 'Ünï'.encode('utf-8')}
        # Each encoding.
        for encoding, data in names.items():
            # subTest labels a failure with the encoding.
            with self.subTest(encoding=encoding):
                # Encoding byte, text, and the terminator (two zero bytes for UTF-16, one otherwise).
                body = bytes([encoding]) + data + (b'\0\0' if encoding in (1, 2) else b'\0')
                # The plain name stays "Plain"; the others decode to the accented text.
                self.assertEqual(chapter_sound._decode_text(body), 'Plain' if encoding == 0 else 'Ünï')

    # Stopping ------------------------------------------------------------------------------------------------
    # Scenario: make the verification step and then the write step fail with an error.
    # A failure means an interrupted or failed save changes the original file or leaves temporary files behind.
    def test_the_original_is_unchanged_when_the_copy_fails_its_checks(self):
        # Imported here because only this test needs it.
        from unittest.mock import patch
        # A 2.4 MP3 with chapters.
        path = self.mp3('stop.mp3', version=4)
        # A checksum of the original.
        before = saving.sha(path)
        # Two stages to break: the picture verification and the MP3 writing.
        for module, attribute in ((chapter_save, 'verify_mp3_pictures'), (chapter_sound, 'write_mp3')):
            # subTest labels a failure with the stage.
            with self.subTest(stage=attribute):
                # Replace that stage with a function that raises, for this block only.
                with patch.object(module, attribute, side_effect=ValueError('Stopped at your request.')):
                    # The save must stop with an error.
                    with self.assertRaises(ValueError):
                        # Try to save pictures.
                        self.saver.save(path, self.give())
                # The original is byte-identical.
                self.assertEqual(saving.sha(path), before)
                # No temporary files are left beside it.
                self.assertEqual(self.saver.leftovers(path), [])


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
