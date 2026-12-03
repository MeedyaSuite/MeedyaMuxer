# Saving chapters into an MP3 with a version 2.4 tag that must become 2.3: the agreed list, the name, the date.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only; real FFmpeg. The Trash is a folder."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_pictures as pictures
import chapter_saving as saving
import chapter_sound
import media_fixtures as media

THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


def name(text, language='en'):
    return {'name': text, 'language': language}


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class Mp3TagLoss(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        picture = cls.root / 'p.jpg'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=320x180',
                        '-frames:v', '1', '-q:v', '3', str(picture)], check=True)
        cls.jpeg = picture.read_bytes()

    def setUp(self):
        Mp3TagLoss.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def mp3(self, date='2020-05-01', filename='sound.mp3'):
        path = self.folder / filename
        listing = self.folder / 'seed.ffmeta'
        listing.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in THREE))
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-i', listing, '-map',
                  '0:a', '-map_chapters', '1', '-c:a', 'libmp3lame', '-metadata', 'artist=A', '-metadata', f'date={date}',
                  '-metadata', 'artist-sort=A, A', '-id3v2_version', '4', path)
        return path

    def give(self, document):
        for chapter in document['editions'][0]['chapters']:
            chapter['picture'] = pictures.store(self.saver.pictures, self.jpeg, 'file')

    def frames(self, path):
        return {i: raw for i, raw in chapter_sound.read_tag(chapter_sound.tag_head(path))[1]}

    def check(self, path, document):
        return chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp3',
                                        'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)

    def test_the_save_refuses_to_drop_more_than_the_list_the_person_agreed_to(self):
        path = self.mp3()
        before = path.read_bytes()
        with self.assertRaises(ValueError) as caught:
            self.saver.save(path, self.give, agreedTagLoss=[])
        self.assertIn('TSOP', str(caught.exception))
        self.assertEqual(path.read_bytes(), before)   # nothing was changed
        with self.assertRaises(ValueError):
            self.saver.save(path, self.give)           # no list sent at all: the same refusal
        self.saver.save(path, self.give, agreedTagLoss=['TSOP'])
        self.assertEqual(chapter_sound.read_tag(chapter_sound.tag_head(path))[0], 3)
        self.assertNotIn('TSOP', self.frames(path))

    def test_the_check_sends_the_list_that_the_save_then_accepts(self):
        path = self.mp3()
        document = self.saver.read(path)[0]
        self.give(document)
        result = self.check(path, document)
        self.assertEqual(result['tagLost'], ['TSOP'])
        self.saver.save(path, self.give, agreedTagLoss=result['tagLost'])

    def test_a_date_with_seconds_keeps_year_day_and_time_and_lists_the_seconds_as_lost(self):
        path = self.mp3(date='2020-05-01T12:34:56')
        self.assertIn('TDRC', self.frames(path))
        document = self.saver.read(path)[0]
        self.give(document)
        result = self.check(path, document)
        self.assertIn('TDRC (the seconds of the time)', result['tagLost'])
        self.assertIn('tag frame: TDRC (the seconds of the time) cannot be held in version 2.3 and is left out',
                      [i['id'] for i in result['losses']])
        self.assertNotIn('tag frame: TDRC has no version 2.3 form and is left out', [i['id'] for i in result['losses']])
        with self.assertRaises(ValueError):
            self.saver.save(path, self.give, agreedTagLoss=['TSOP'])   # the seconds were not agreed to
        self.saver.save(path, self.give, agreedTagLoss=result['tagLost'])
        frames = self.frames(path)
        self.assertNotIn('TDRC', frames)
        self.assertEqual({k: frames[k][11:] for k in ('TYER', 'TDAT', 'TIME')},
                         {'TYER': b'2020', 'TDAT': b'0105', 'TIME': b'1234'})

    def test_the_check_uses_the_main_language_name_that_the_save_writes(self):
        """The second chapter lists a long name in a minor language first; the save writes the main language's short one,
        so nothing needs version 2.3 and nothing is lost: the check must say the same."""
        path = self.mp3()
        document = self.saver.read(path)[0]
        document['editions'][0]['chapters'][1]['names'] = [name('x' * 200, 'fr'), name('Main', 'en')]
        document['editions'][0]['chapters'][0]['names'] = [name('Intro', 'en')]
        result = self.check(path, document)
        self.assertEqual(result['tagLost'], [])
        self.assertEqual([i for i in result['losses'] if i['kind'] == 'tag-frames'], [])
        def change(d):
            d['editions'][0]['chapters'][0]['names'] = [name('Intro', 'en')]
            d['editions'][0]['chapters'][1]['names'] = [name('x' * 200, 'fr'), name('Main', 'en')]
        self.saver.save(path, change)   # no agreed list: nothing may be lost
        self.assertEqual(chapter_sound.read_tag(chapter_sound.tag_head(path))[0], 4)


if __name__ == '__main__':
    unittest.main()
