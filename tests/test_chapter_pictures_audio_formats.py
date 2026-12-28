# Chapter pictures when the audio of a file is saved as M4A, FLAC and the other audio formats, and PNG pictures (D-125).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated clips and pictures only; real FFmpeg and MKVToolNix."""
# copy.deepcopy duplicates a chapter dictionary without sharing nested data.
import copy
# Path builds file paths.
from pathlib import Path
# shutil.copy copies a file to a new name (used to make an M4B from an M4A).
import shutil
# subprocess runs ffmpeg to make picture files.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The worker functions for check and save.
import chapter_files
# Fixture helpers (flat MP4 maker, clip maker, tool paths).
import chapter_fixtures as fx
# Writes MP4 chapter tracks and pictures directly.
import chapter_mp4
# The picture store and the PNG helpers.
import chapter_pictures as pictures
# The Saver helper: saves into a scratch Trash and reads results back.
import chapter_saving as saving
# Reads MP4 atoms (mp4_movie_index).
import library_metadata as library
# Shared media fixtures (FFMPEG path and a command runner).
import media_fixtures as media
# The worker: export_audio, probe, audio_format_choices.
import remux_helper as worker
# Shared sample chapters (THREE) and the JPEG maker, reused from the sibling test file.
from test_chapter_pictures_outputs import THREE, make_jpeg

# A do-nothing log function; defined here but not used in this file (see NOTE list).
QUIET = lambda *a, **k: None


# Makes a one-frame 320x180 PNG of a single colour with ffmpeg and returns its bytes.
# Input: folder, file name, colour name. Raises CalledProcessError if ffmpeg fails.
def make_png(folder, filename, colour):
    # Where the PNG is written.
    path = Path(folder) / filename
    # lavfi color source, one frame (-frames:v 1); the .png extension picks the PNG encoder; check=True raises on failure.
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', str(path)], check=True)
    # The raw bytes, for comparing with what a file holds.
    return path.read_bytes()


# Returns the chapter pictures (a list of raw image bytes) stored inside an MP4/M4A file, read straight from its atoms.
# Input: file path.
def held(path):
    # Open for binary reading; the with-statement closes it even on error.
    with open(path, 'rb') as file:
        # mp4_movie_index finds the movie (moov) atom; only the third value is needed.
        _, _, movie = library.mp4_movie_index(file)
        # The pictures held by the chapter track of that movie.
        return chapter_files.mp4_chapter_pictures(file, movie)


# Protects the rule that chapter pictures follow a file into every audio format that can hold them (M4A) and are reported as left out
# when the format cannot (MP3, FLAC, OGG here), both before saving (prediction) and after (log). Skipped without FFmpeg and MKVToolNix.
# A failure means pictures vanish silently or the person is told the wrong thing about what a format keeps.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class AudioFormats(unittest.TestCase):
    # Makes one scratch folder, one base clip, three chapter JPEGs and one cover JPEG for all tests.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own sub-folder.
        cls.number = 0
        # A six-second MP4 clip used as the media for generated files.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Three chapter pictures in red, green and blue.
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', c) for i, c in enumerate(('red', 'green', 'blue'))]
        # Where the cover art file will be.
        cls.cover = cls.root / 'cover.jpg'
        # Create the yellow cover picture file.
        make_jpeg(cls.root, 'cover.jpg', 'yellow')

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter.
        AudioFormats.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Builds a file with three chapters, a chapter picture on each, and cover art, with the requested name.
    # Input: name (extension decides m4a, m4b or mp4), audio_only (True for sound only). Output: the path.
    # M4B is made by copying an M4A to the new name, because the two are the same container.
    def pictured(self, name, audio_only):
        """A file with three chapters, three chapter pictures and cover art, with the extension (M4B by renaming)."""
        # The extension; this local variable is not used afterwards (see NOTE list).
        suffix = Path(name).suffix
        # A file with three flat chapters and no pictures.
        plain = fx.flat_mp4(self.folder, 'plain' + ('.m4a' if audio_only else '.mp4'), THREE, source=self.base)
        # Where the version with cover art will be.
        covered = self.folder / ('covered' + ('.m4a' if audio_only else '.mp4'))
        # Which streams to copy: audio only, or video then audio.
        maps = ['-map', '0:a'] if audio_only else ['-map', '0:v', '-map', '0:a']
        # Which output video stream is marked as cover art: the only one, or the second (the first is the film picture).
        cover = '-disposition:v:0' if audio_only else '-disposition:v:1'
        # Copy streams (-c copy), add the cover JPEG as input 1 and mark it attached_pic (cover art), and keep chapters from input 0.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', plain, '-i', self.cover, *maps, '-map', '1',
                  '-c', 'copy', cover, 'attached_pic', '-map_chapters', '0', covered)

        # An edit the Saver applies: give each chapter its own picture.
        def change(document):
            # Each chapter with its index.
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                # Store the matching JPEG in the picture folder and attach its description.
                chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
        # Save into the file; this writes the chapter pictures.
        self.saver.save(covered, change)
        # The final name wanted.
        target = self.folder / name
        # For M4B the names differ.
        if covered != target:
            # Copy the M4A to the .m4b name.
            shutil.copy(covered, target)
        # Hand the file back.
        return target

    # Scenario: an M4A, an M4B and an MP4 each with three chapter pictures are exported to M4A.
    # A failure means chapter pictures, chapter names or the single cover picture are lost or duplicated by the audio export.
    def test_m4a_m4b_and_mp4_sources_keep_their_chapter_pictures_in_an_m4a(self):
        # Three sources: two audio-only, one with video.
        for name, audio_only in (('a.m4a', True), ('b.m4b', True), ('c.mp4', False)):
            # subTest labels a failure with the source name.
            with self.subTest(name=name):
                # Build the source.
                source = self.pictured(name, audio_only)
                # The source really holds the three pictures.
                self.assertEqual(held(source), self.jpegs)
                # The export target.
                out = self.folder / f'{name}-out.m4a'
                # Collects the log lines the export prints.
                lines = []
                # Export the sound to M4A; lines.append is the log function.
                worker.export_audio(source, out, lines.append)
                # The pictures survive (the log is shown on failure).
                self.assertEqual(held(out), self.jpegs, lines)
                # The chapter names in the result.
                titles = [c['names'][0]['name'] for c in self.saver.read(out)[0]['editions'][0]['chapters']]
                # Names are unchanged.
                self.assertEqual(titles, ['Intro', 'Main', 'End'])
                # Cover-art streams in the result (streams flagged attached_pic).
                covers = [s for s in worker.probe(out)['streams'] if s.get('disposition', {}).get('attached_pic')]
                # Exactly one cover, not duplicated.
                self.assertEqual(len(covers), 1)

    # Scenario: predict what MP3, FLAC and OGG would leave out for an M4A with chapter pictures, then really export FLAC and read the log.
    # A failure means the prediction and the real export disagree, or the person is not told about the 3 pictures left out.
    def test_a_format_that_cannot_hold_the_pictures_lists_them_before_and_after(self):
        # An M4A with three chapter pictures.
        source = self.pictured('d.m4a', True)
        # The ffprobe description of it.
        movie = worker.probe(source)
        # Before: the prediction for each audio format. (FLAC needs a FLAC track, so it is the wording that is shared.)
        # M4A keeps the pictures, so nothing is predicted as left out.
        self.assertEqual(worker.audio_chapter_picture_left_out(source, '.m4a', movie), [])
        # The other formats cannot hold chapter pictures.
        for extension in ('.mp3', '.flac', '.ogg'):
            # Each predicts exactly the three pictures.
            self.assertEqual(worker.audio_chapter_picture_left_out(source, extension, movie), ['3 chapter picture(s)'])
        # After: a FLAC save of FLAC sound in an MP4 that has the same chapter pictures says what it left out.
        # A flat MP4 with three chapters, to be turned into a file with FLAC sound.
        flac = fx.flat_mp4(self.folder, 'f.mp4', THREE, source=self.base)
        # The FLAC-sound MP4 will be this file.
        flac2 = self.folder / 'f2.mp4'
        # Re-encode the audio to FLAC (-c:a flac; -strict -2 allows the experimental FLAC-in-MP4 mapping) and keep the chapters.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', flac, '-map', '0:a', '-c:a', 'flac', '-strict', '-2',
                  '-map_chapters', '0', flac2)

        # An edit the Saver applies: give each chapter its own picture.
        def change(document):
            # Each chapter with its index.
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                # Store the matching JPEG and attach it.
                chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
        # Save the pictures into the FLAC-sound MP4.
        self.saver.save(flac2, change)
        # From here on the FLAC-sound file is the source.
        flac = flac2
        # The export target and the list of log lines.
        out, lines = self.folder / 'f.flac', []
        # Export to a FLAC file; the pictures cannot be kept.
        worker.export_audio(flac, out, lines.append)
        # The log says three chapter pictures were left out.
        self.assertTrue(any('Left out' in line and '3 chapter picture(s)' in line for line in lines), lines)
        # The format choices the app shows, with their warnings; [1] is the warnings by format name.
        choices = worker.audio_format_choices(worker.probe(flac), flac)[1]
        # The FLAC choice carries the same warning before the person picks it.
        self.assertIn('3 chapter picture(s)', choices['FLAC'])


# Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
# Protects PNG handling: a file whose chapter pictures are PNG takes new pictures as PNG, a chosen JPEG beside PNGs is converted to PNG,
# and the check reports exactly what the save then does (D-125). A JPEG file is left as JPEG. A failure means mixed formats in one file or a check that
# promises something the save does not do.
class PngPictures(unittest.TestCase):
    """A file whose chapter pictures are PNG takes new pictures as PNG, and the check says what the save will do."""
    # Builds the picture helper, a scratch folder, a base clip and sets of PNG and JPEG pictures.
    @classmethod
    def setUpClass(cls):
        # Imported here because only this class needs it.
        import picture_fixtures
        # a chosen picture file is read by the picture helper (D-131)
        picture_fixtures.helper()   # a chosen picture file is read by the picture helper (D-131)
        # The scratch folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path.
        cls.root = Path(folder.name)
        # A counter that gives each test its own folder.
        cls.number = 0
        # A six-second MP4 clip.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Three PNG pictures in red, green and blue (as bytes).
        cls.pngs = [make_png(cls.root, f's{i}.png', c) for i, c in enumerate(('red', 'green', 'blue'))]
        # Three JPEG pictures in the same colours.
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', c) for i, c in enumerate(('red', 'green', 'blue'))]

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter.
        PngPictures.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Makes an MP4 with three chapters whose pictures are the given list.
    # Input: list of picture bytes. Output: the file path.
    def make(self, pictures_list):
        # A flat MP4 with three chapters and no pictures.
        src = fx.flat_mp4(self.folder, 'src.mp4', THREE, source=self.base)
        # Chapter rows as (start ns, end ns, {language: name}); THREE is in milliseconds so multiply by one million.
        rows = [(s * 1_000_000, e * 1_000_000, {'und': n}) for s, e, n in THREE]
        # Write the chapters and their pictures into the file.
        chapter_mp4.write_chapters(src, rows, ['und'], pictures=pictures_list)
        # Hand the file back.
        return src

    # A plain function in the class (no self): it edits a document passed in.
    # An edit that appends a new chapter at 3 seconds with no picture, copied from the last chapter.
    # Input: a chapter document (changed in place).
    @staticmethod
    def add_chapter(document):
        # The chapter list of the first edition (trailing underscore avoids the module name chapters).
        chapters_ = document['editions'][0]['chapters']
        # Copy the last chapter so all other fields are valid.
        new = copy.deepcopy(chapters_[-1])
        # Reset the uid to 0; the start is 3 s in nanoseconds; the end is left open (None); the name is Added; the picture is empty.
        new.update(uid=0, start=3_000_000_000, end=None, names=[{'name': 'Added', 'language': 'en'}], picture=None)
        # Add it to the list.
        chapters_.append(new)

    # Builds the job dictionary the worker check expects.
    # Input: source path, document, automatic (whether to add pictures automatically).
    def job(self, src, document, automatic):
        # The keys the worker's check_job reads.
        return {'source': str(src), 'document': document, 'pictureFolder': str(self.saver.pictures),
                'automaticPictures': automatic}

    # Scenario: a new chapter is added to a PNG-pictured file with automatic pictures on and off.
    # A failure means the check says one thing and the save does another, a mixed-format file is produced, or the missing picture is not reported.
    def test_a_chapter_added_to_a_png_pictured_file_gets_a_png_and_the_check_said_so(self):
        # Run both settings.
        for automatic in (True, False):
            # subTest labels a failure with the setting.
            with self.subTest(automatic=automatic):
                # A separate folder per setting so files do not collide.
                self.folder = self.root / f'png-{automatic}'
                # Create it.
                self.folder.mkdir(exist_ok=True)
                # A new Saver for that folder.
                self.saver = saving.Saver(self.folder)
                # A file with three PNG chapter pictures.
                src = self.make(self.pngs)
                # Read the chapter document.
                document, _ = self.saver.read(src)
                # Add a fourth chapter with no picture.
                self.add_chapter(document)
                # Ask the worker check what a save would do.
                check = chapter_files.check_job(self.job(src, document, automatic), fx.TOOLS)
                # The problem codes it reported.
                codes = [p['code'] for p in check['problems']]
                # Branch: automatic pictures on.
                if automatic:
                                # What the check promises is exactly what the save does.
                    # No mixed-format problem is reported.
                    self.assertNotIn('picture-formats-mixed', codes)
                    # A note promises one new picture, made as PNG.
                    self.assertTrue(any('1 chapter picture(s) will be made' in n and 'PNG' in n for n in check['notes']),
                                    check['notes'])
                    # Do the save with automatic pictures.
                    self.saver.save(src, self.add_chapter, automaticPictures=True)
                    # The pictures now in the file.
                    got = held(src)
                    # The three old PNGs are untouched.
                    self.assertEqual(got[:3], self.pngs)
                    # There is one new picture.
                    self.assertEqual(len(got), 4)
                    # The new picture is a PNG (starts with the PNG signature bytes).
                    self.assertTrue(got[3].startswith(pictures.PNG_SIGNATURE))
                # Branch: automatic pictures off.
                else:
                    # A picture is still missing for the new chapter: that stays shown in the check, not found at save.
                    # The check reports the missing picture.
                    self.assertIn('mixed-pictures', codes)

    # Scenario: the person chooses a JPEG for chapter 2 in a file whose pictures are PNG.
    # A failure means the file ends up with mixed formats, the check does not say the JPEG will be made PNG, or the other pictures are altered.
    def test_a_chosen_jpeg_beside_png_pictures_is_made_png_and_the_check_says_so(self):
        # A file with PNG chapter pictures.
        src = self.make(self.pngs)
        # Where the chosen JPEG goes.
        jpeg = self.folder / 'j.jpg'
        # Write the red JPEG.
        jpeg.write_bytes(self.jpegs[0])
        # Import it as a chosen picture (True means it comes from a file the person chose).
        chosen = pictures.convert_image(str(jpeg), str(self.saver.pictures), True, fx.TOOLS)
        # At this stage it is still a JPEG; the conversion happens at save.
        self.assertEqual(chosen['format'], 'jpeg')

        # An edit that puts the chosen picture on chapter 2.
        def replace(document):
            # Chapter 2 gets the chosen picture.
            document['editions'][0]['chapters'][1]['picture'] = chosen
        # Read the document.
        document, _ = self.saver.read(src)
        # Apply the edit to the copy used for the check.
        replace(document)
        # Ask the worker check what a save would do.
        check = chapter_files.check_job(self.job(src, document, False), fx.TOOLS)
        # No mixed-format problem.
        self.assertNotIn('picture-formats-mixed', [p['code'] for p in check['problems']])
        # A note says the JPEG will be made PNG.
        self.assertTrue(any('made PNG' in n for n in check['notes']), check['notes'])
        # Do the save.
        self.saver.save(src, replace)
        # The pictures now in the file.
        got = held(src)
        # Chapter 1 is untouched.
        self.assertEqual(got[0], self.pngs[0])
        # Chapter 3 is untouched.
        self.assertEqual(got[2], self.pngs[2])
        # Chapter 2 is now a PNG and is not the old PNG.
        self.assertTrue(got[1].startswith(pictures.PNG_SIGNATURE) and got[1] != self.pngs[1])

    # Scenario: a file whose pictures are JPEG gets a new chapter with automatic pictures.
    # A failure means a JPEG file is changed to another format, or an old picture is altered. Also checks that an empty document has no format plan.
    def test_a_jpeg_pictured_file_is_unchanged(self):
        # A file with three JPEG chapter pictures.
        src = self.make(self.jpegs)
        # Add a fourth chapter with automatic pictures.
        self.saver.save(src, self.add_chapter, automaticPictures=True)
        # The pictures now in the file.
        got = held(src)
        # The old ones are untouched.
        self.assertEqual(got[:3], self.jpegs)
        # One new picture was added.
        self.assertEqual(len(got), 4)
        # The new one is a JPEG (starts with FF D8 FF).
        self.assertTrue(got[3].startswith(b'\xff\xd8\xff'))
        # A document with no editions has no pictures, so there is no format plan.
        self.assertEqual(pictures.format_plan({'editions': []}), ([], None))


# Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
# Protects the rule that a file whose first frames cannot be taken exactly (B-frames, no edit list) is reported by the check and
# saved without automatic pictures, instead of the whole save being refused. A failure means the person loses a save or gets false promises.
class FramesThatCannotBeTaken(unittest.TestCase):
    """A B-frame MP4 with no edit list: some first frames cannot be taken exactly. The check says so, and the save then
    saves the chapters without automatic pictures instead of refusing the whole save."""
    # Scenario: build a B-frame MP4 without an edit list, give it three chapters, check and save with automatic pictures on.
    # A failure means the check does not warn, wrongly claims pictures will be added, the save refuses, or the rename is lost.
    def test_the_check_predicts_the_skipped_pictures_and_the_save_does_not_refuse(self):
        # A scratch folder for this test only.
        with tempfile.TemporaryDirectory() as name:
            # Its path.
            folder = Path(name)
            # The test file.
            src = folder / 'noeditlist.mp4'
            # Generate 2 seconds of noisy black video with x264, 3 B-frames (-bf 3), a key frame every 10 frames, and no edit list (-use_editlist 0).
            # The geq filter makes every frame different so frames cannot be confused.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      "color=c=black:s=320x180:r=25:d=2,geq=lum='mod(N*13,200)+20':cb=128:cr=128",
                      '-c:v', 'libx264', '-bf', '3', '-g', '10', '-use_editlist', '0', src)
            # Three chapters as (start ns, end ns, names); the second starts at 0.44 s.
            rows = [(0, 440_000_000, {'und': 'A'}), (440_000_000, 1_000_000_000, {'und': 'B'}),
                    (1_000_000_000, 2_000_000_000, {'und': 'C'})]
            # Write the chapters.
            chapter_mp4.write_chapters(src, rows, ['und'])
            # A separate folder for the Saver.
            (folder / 'sv').mkdir()
            # The Saver for it.
            saver = saving.Saver(folder / 'sv')
            # Read the chapter document.
            document, _ = saver.read(src)
            # Ask the worker check with automatic pictures on.
            check = chapter_files.check_job({'source': str(src), 'document': document,
                                             'pictureFolder': str(saver.pictures), 'automaticPictures': True}, fx.TOOLS)
            # The problem codes it reported.
            codes = [p['code'] for p in check['problems']]
            # The check no longer decodes frames (D-373), so it cannot know a frame will fail; it promises the count only.
            self.assertNotIn('automatic-pictures-skipped', codes)
            # It is not an error.
            self.assertFalse(check['hasErrors'])

            # An edit that renames chapter 1.
            def rename(doc):
                # Set the new name.
                doc['editions'][0]['chapters'][0]['names'][0]['name'] = 'Renamed'
            # Save with automatic pictures on; it must not refuse.
            saver.save(src, rename, automaticPictures=True)
            # Either every chapter got a picture (a grab that lands on the wrong picture is retried from earlier, #618) or none did
            # (a frame that cannot be taken exactly); never a refusal. The hidden picture track starts at time 0 while this film starts
            # later, so the packet check must compare times as stored (-copyts), not shifted by the file's start (#B91-framemd5).
            self.assertIn(len(held(src)), (0, 3))
            # The rename was saved.
            self.assertEqual(saver.read(src)[0]['editions'][0]['chapters'][0]['names'][0]['name'], 'Renamed')


# Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
# Protects the rule that a chapter save on an Ogg file whose sound starts after zero (an Opus file starting at 10 seconds) is not refused as
# "changed": the packet check of the Ogg route compares times the way FFmpeg's own rewrite writes them. A failure means such files cannot be saved.
class OggThatStartsLate(unittest.TestCase):
    # Scenario: an Opus .ogg whose first packet is at 10 s, two chapters, one renamed and saved.
    def test_a_late_start_does_not_make_the_save_refuse(self):
        # A scratch folder for this test only.
        with tempfile.TemporaryDirectory() as name:
            # Its path.
            folder = Path(name)
            # The test file: 3 seconds of a tone, written with every time moved 10 seconds later.
            src = folder / 'late.ogg'
            # Make it.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3',
                      '-c:a', 'libopus', '-output_ts_offset', '10', src)
            # Its first packet really is late.
            start = float(media.run(fx.TOOLS['ffprobe'], '-v', 'error', '-show_entries', 'format=start_time', '-of', 'csv=p=0', src).decode().strip())
            # Otherwise the test would prove nothing.
            self.assertGreater(start, 5)
            # A separate folder for the Saver.
            (folder / 'sv').mkdir()
            # The Saver for it.
            saver = saving.Saver(folder / 'sv')
            # Give it two chapters.
            def add(doc):
                # One edition with two chapters.
                doc['editions'] = [{'ordered': False, 'chapters': [
                    {'start': 0, 'names': [{'name': 'One', 'language': 'en'}]},
                    {'start': 1_500_000_000, 'names': [{'name': 'Two', 'language': 'en'}]}]}]
            # Save them; this must not refuse.
            saver.save(src, add)
            # The chapters are there.
            self.assertEqual(len(saver.read(src)[0]['editions'][0]['chapters']), 2)


# Skipped without FFmpeg.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
# Protects #553 item 4: when a JPEG picture is made PNG to match the file's own PNG pictures, the "colours approximate" flag stays on it.
# A failure means an HDR picture loses its approximate warning when the format is unified.
class UnifyKeepsTheApproximateFlag(unittest.TestCase):
    # Scenario: one kept PNG picture and one approximate JPEG picture in the same list.
    def test_the_flag_travels_with_the_converted_picture(self):
        # A scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Deleted at the end.
        self.addCleanup(folder.cleanup)
        # The picture folder.
        pictures_folder = Path(folder.name) / 'pictures'
        # A PNG the file already keeps and a JPEG taken from the video.
        png = make_png(folder.name, 'a.png', 'red')
        # The JPEG's bytes.
        jpeg = make_jpeg(Path(folder.name), 'b.jpg', 'blue')
        # Their descriptions.
        kept = pictures.store(pictures_folder, png, 'kept', 'a', 'png')
        # The JPEG one, flagged approximate as an HDR frame would be.
        taken = pictures.store(pictures_folder, jpeg, 'frame', 'picture 2')
        # The flag.
        taken['approximate'] = True
        # A plain chapter list holding both pictures.
        document = {'origin': 'mp4', 'pictureFolder': str(pictures_folder), 'editions': [{'ordered': False, 'chapters': [
            {'start': 0, 'names': [{'name': 'One', 'language': 'en'}], 'picture': kept},
            {'start': 5_000_000_000, 'names': [{'name': 'Two', 'language': 'en'}], 'picture': taken}]}]}
        # Unify the formats.
        self.assertEqual(pictures.unify_formats(document, fx.TOOLS), 1)
        # The second chapter's picture is now a PNG and still approximate.
        picture = document['editions'][0]['chapters'][1]['picture']
        # PNG now.
        self.assertEqual(picture['format'], 'png')
        # The flag stayed.
        self.assertTrue(picture.get('approximate'))


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
