# Saving chapters into an MP3 with a version 2.4 tag that must become 2.3: the agreed list, the name, the date.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated files only; real FFmpeg. The Trash is a folder."""
# Path builds file paths.
from pathlib import Path
# subprocess runs ffmpeg to make the seed clip and the cover picture.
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
# The worker functions behind the check and save commands.
import chapter_files
# Fixture helpers (tool paths, HAVE_MKV).
import chapter_fixtures as fx
# The picture store the saved chapters point at.
import chapter_pictures as pictures
# The Saver helper: saves into a scratch Trash and reads results back.
import chapter_saving as saving
# Reads the ID3 tag of an MP3 so the test can inspect which frames survive.
import chapter_sound
# Shared media fixtures (FFMPEG path and a command runner).
import media_fixtures as media

# Three chapters as (start ms, end ms, title): Intro, Main, End.
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


# Builds one chapter name entry: the text and its language code.
# Input: text, language (default English). Output: a dict.
def name(text, language='en'):
    # The dict shape the chapter document uses for a name.
    return {'name': text, 'language': language}


# Protects the MP3 save rule: an ID3 version 2.4 tag is rewritten as 2.3 for chapters, and frames that 2.3 cannot hold
# may be dropped only if the person agreed to the exact list (never lose data silently).
# A failure means a save could silently delete tag data or the check could promise something the save does not do.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class Mp3TagLoss(unittest.TestCase):
    # Makes one shared scratch folder and one small red JPEG used as every chapter picture.
    @classmethod
    def setUpClass(cls):
        # The folder disappears when the class finishes.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path for the tests.
        cls.root = Path(folder.name)
        # A counter that gives each test its own sub-folder.
        cls.number = 0
        # Where the cover JPEG will be written.
        picture = cls.root / 'p.jpg'
        # Make a one-frame 320x180 red picture with ffmpeg (lavfi color source, JPEG quality 3); check=True raises if ffmpeg fails.
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=320x180',
                        '-frames:v', '1', '-q:v', '3', str(picture)], check=True)
        # Keep the JPEG bytes in memory for the tests.
        cls.jpeg = picture.read_bytes()

    # Gives each test a fresh numbered folder and a Saver.
    def setUp(self):
        # Increment the class-wide counter (self.number would only change the instance).
        Mp3TagLoss.number += 1
        # The per-test folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The Saver gives scratch tools and Trash plus save and read helpers.
        self.saver = saving.Saver(self.folder)

    # Makes a 4-second MP3 with three chapters, an artist, an artist-sort name and the given date, tagged ID3 version 2.4.
    # Input: date text, file name. Output: the file path. The artist-sort tag becomes the TSOP frame, which version 2.3 cannot hold.
    def mp3(self, date='2020-05-01', filename='sound.mp3'):
        # Where the MP3 goes.
        path = self.folder / filename
        # An ffmetadata file that carries the three chapters into the MP3.
        listing = self.folder / 'seed.ffmeta'
        # Write the header and one [CHAPTER] block per chapter (times in milliseconds).
        listing.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in THREE))
        # Run ffmpeg: a 4-second sine tone as audio, the chapter file as input 1, map the audio and the chapters, encode with libmp3lame,
        # set the tags and write an ID3 version 2.4 tag (-id3v2_version 4).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-i', listing, '-map',
                  '0:a', '-map_chapters', '1', '-c:a', 'libmp3lame', '-metadata', 'artist=A', '-metadata', f'date={date}',
                  '-metadata', 'artist-sort=A, A', '-id3v2_version', '4', path)
        # Hand the file back.
        return path

    # A document edit used by saves: attaches the red JPEG as a picture on every chapter of the first edition.
    def give(self, document):
        # Each chapter of the first edition.
        for chapter in document['editions'][0]['chapters']:
            # Store the JPEG in the Saver's picture folder and put its description on the chapter.
            chapter['picture'] = pictures.store(self.saver.pictures, self.jpeg, 'file')

    # Returns the ID3 frames of an MP3 as {frame id: raw bytes}, read straight from the file head.
    def frames(self, path):
        # read_tag returns (version, frames); [1] is the list of (id, raw) pairs.
        return {i: raw for i, raw in chapter_sound.read_tag(chapter_sound.tag_head(path))[1]}

    # Runs the worker check (--check-chapters) for an MP3 output on the given document and returns its reply dict.
    def check(self, path, document):
        # The job names the source, the document, the output format and the picture folder.
        return chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp3',
                                        'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)

    # Scenario: save without agreeing to drop TSOP, then with no list at all, then with the agreed list.
    # A failure means data is dropped without consent, the file is changed on a refusal, or the agreed save does not produce a 2.3 tag.
    def test_the_save_refuses_to_drop_more_than_the_list_the_person_agreed_to(self):
        # A fresh MP3 with a 2.4 tag.
        path = self.mp3()
        # Remember the exact bytes to prove a refusal changes nothing.
        before = path.read_bytes()
        # An empty agreed list is not enough: TSOP would be lost.
        with self.assertRaises(ValueError) as caught:
            # Save with an empty agreed-loss list.
            self.saver.save(path, self.give, agreedTagLoss=[])
        # The refusal message names the frame that would be lost.
        self.assertIn('TSOP', str(caught.exception))
        self.assertEqual(path.read_bytes(), before)   # nothing was changed
        # No list sent at all: the same refusal.
        with self.assertRaises(ValueError):
            self.saver.save(path, self.give)           # no list sent at all: the same refusal
        # Agree to lose TSOP: the save now succeeds.
        self.saver.save(path, self.give, agreedTagLoss=['TSOP'])
        # The saved tag is version 2.3.
        self.assertEqual(chapter_sound.read_tag(chapter_sound.tag_head(path))[0], 3)
        # The frame that cannot be held is gone.
        self.assertNotIn('TSOP', self.frames(path))

    # Scenario: the check reply lists the frames a save would lose, and that exact list is accepted by the save.
    # A failure means the check and the save disagree, so the person would be asked to agree to the wrong list.
    def test_the_check_sends_the_list_that_the_save_then_accepts(self):
        # A fresh MP3 with a 2.4 tag.
        path = self.mp3()
        # Read the chapter document the app would show; [0] is the document.
        document = self.saver.read(path)[0]
        # Attach pictures so the save path for pictures is exercised too.
        self.give(document)
        # Ask the worker what a save would lose.
        result = self.check(path, document)
        # Exactly TSOP would be lost.
        self.assertEqual(result['tagLost'], ['TSOP'])
        # Saving with the list from the check must succeed (no exception).
        self.saver.save(path, self.give, agreedTagLoss=result['tagLost'])

    # Scenario: the date is 2020-05-01T12:34:56. Version 2.3 splits a date into year, day-month and hour-minute frames, which cannot hold seconds.
    # A failure means the seconds are lost without being listed, the date frames are wrong, or TDRC (the 2.4 date frame) is left behind.
    def test_a_date_with_seconds_keeps_year_day_and_time_and_lists_the_seconds_as_lost(self):
        # An MP3 whose date includes seconds.
        path = self.mp3(date='2020-05-01T12:34:56')
        # The 2.4 tag really holds TDRC to begin with.
        self.assertIn('TDRC', self.frames(path))
        # Read the document.
        document = self.saver.read(path)[0]
        # Attach pictures.
        self.give(document)
        # Ask the worker what would be lost.
        result = self.check(path, document)
        # The seconds are named as lost in the agreed-loss list.
        self.assertIn('TDRC (the seconds of the time)', result['tagLost'])
        # The same loss is shown to the person in the list of losses, with the exact wording.
        self.assertIn('tag frame: TDRC (the seconds of the time) cannot be held in version 2.3 and is left out',
                      [i['id'] for i in result['losses']])
        # The wording for a fully lost frame must not be used, because only the seconds are lost.
        self.assertNotIn('tag frame: TDRC has no version 2.3 form and is left out', [i['id'] for i in result['losses']])
        # Agreeing only to TSOP is not enough: the seconds were not agreed to, so the save must refuse.
        with self.assertRaises(ValueError):
            self.saver.save(path, self.give, agreedTagLoss=['TSOP'])   # the seconds were not agreed to
        # Saving with the full list succeeds.
        self.saver.save(path, self.give, agreedTagLoss=result['tagLost'])
        # The frames now in the saved file.
        frames = self.frames(path)
        # The 2.4 date frame is gone (2.3 has no TDRC).
        self.assertNotIn('TDRC', frames)
        # Skip the 10-byte frame header and one text-encoding byte ([11:]) and compare the text: year, day and month, hour and minute.
        self.assertEqual({k: frames[k][11:] for k in ('TYER', 'TDAT', 'TIME')},
                         {'TYER': b'2020', 'TDAT': b'0105', 'TIME': b'1234'})

    # Scenario: chapter 2 has a 200-character French name listed first and a short English name second; the save writes the main-language short name.
    # A failure means the check reports a tag loss that the save does not cause (or the reverse), or the tag is not kept at version 2.4.
    def test_the_check_uses_the_main_language_name_that_the_save_writes(self):
        """The second chapter lists a long name in a minor language first; the save writes the main language's short one,
        so nothing needs version 2.3 and nothing is lost: the check must say the same."""
        # A fresh MP3.
        path = self.mp3()
        # Read the document.
        document = self.saver.read(path)[0]
        # A long name in a minor language first, then the short main-language name.
        document['editions'][0]['chapters'][1]['names'] = [name('x' * 200, 'fr'), name('Main', 'en')]
        # The first chapter keeps one English name.
        document['editions'][0]['chapters'][0]['names'] = [name('Intro', 'en')]
        # Ask the worker what would be lost.
        result = self.check(path, document)
        # Nothing is lost.
        self.assertEqual(result['tagLost'], [])
        # And no tag-frame losses are shown either.
        self.assertEqual([i for i in result['losses'] if i['kind'] == 'tag-frames'], [])
        # The same edit as above, written as a function for the Saver to apply to its own copy.
        def change(d):
            # Short English name for chapter 1.
            d['editions'][0]['chapters'][0]['names'] = [name('Intro', 'en')]
            # Long French name first, then the English one, for chapter 2.
            d['editions'][0]['chapters'][1]['names'] = [name('x' * 200, 'fr'), name('Main', 'en')]
        # Save with no agreed list: any loss would raise, so success proves nothing is lost.
        self.saver.save(path, change)   # no agreed list: nothing may be lost
        # The tag stays at version 2.4 because nothing needed the downgrade.
        self.assertEqual(chapter_sound.read_tag(chapter_sound.tag_head(path))[0], 4)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
