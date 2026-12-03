# Chapter pictures already in a file are kept byte for byte: PNG pictures and pictures over 2 MB (review problems 2 and 3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and pictures only; real FFmpeg and MKVToolNix. The Trash is a folder. Nothing is played."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_mp4
import chapter_pictures as pictures
import chapter_save
import chapter_saving as saving
import chapter_sound
import library_metadata as library
import media_fixtures as media
import mp4_edits

THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


def ffmpeg_picture(folder, filename, *source, quality=None):
    path = Path(folder) / filename
    extra = ['-q:v', str(quality)] if quality else []
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', *source, '-frames:v', '1',
                    *extra, str(path)], check=True)
    return path.read_bytes()


def sha(data):
    return hashlib.sha256(data).hexdigest()


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class KeptPictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.jpegs = [ffmpeg_picture(cls.root, f'p{i}.jpg', f'testsrc=s=320x180:r=1,hue=h={i * 90}', quality=3)
                     for i in range(3)]
        cls.pngs = [ffmpeg_picture(cls.root, f'p{i}.png', f'color=c={colour}:s=320x180')
                    for i, colour in enumerate(('red', 'green', 'blue'))]
        # A picture over 2 MB (Apple's chapter art is 3000 by 3000): noise does not compress.
        cls.big = ffmpeg_picture(cls.root, 'big.jpg', 'color=c=gray:s=2000x2000,noise=alls=100:allf=t+u', quality=2)

    def setUp(self):
        KeptPictures.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def held(self, path):
        with open(path, 'rb') as file:
            _, _, movie = library.mp4_movie_index(file)
            return chapter_files.mp4_chapter_pictures(file, movie)

    def sample_entry(self, path):
        with open(path, 'rb') as file:
            _, _, movie = library.mp4_movie_index(file)
            _, images, _, tracks = chapter_mp4.plan_all(movie)
            return mp4_edits._table(tracks[images[0]])[b'stsd'][12:16]

    def png_movie(self):
        """A MOV whose hidden picture track holds real PNG pictures (a `png ` track), made without this app's writer."""
        path = chapter_files_flat(self.folder, self.base)
        self.saver.save(path, lambda d: [c.__setitem__('picture', pictures.store(self.saver.pictures, self.jpegs[n], 'file'))
                                         for n, c in enumerate(d['editions'][0]['chapters'])])
        padded = []
        with open(path, 'r+b') as file:
            _, _, movie = library.mp4_movie_index(file)
            _, images, _, tracks = chapter_mp4.plan_all(movie)
            for number, (_, _, offset, size, _) in enumerate(mp4_edits.text_samples(tracks[images[0]])):
                data = self.pngs[number] + bytes(size - len(self.pngs[number]))   # bytes after IEND are ignored
                file.seek(offset)
                file.write(data)
                padded.append(data)
        raw = path.read_bytes()
        at = raw.find(b'jpeg\x00\x00\x00\x00\x00\x00\x00\x01')
        self.assertGreater(at, 0)
        with open(path, 'r+b') as file:
            file.seek(at)
            file.write(b'png ')
        self.assertEqual(self.sample_entry(path), b'png ')
        return path, padded

    # PNG pictures -------------------------------------------------------------------------------------------
    def test_png_chapter_pictures_are_read_shown_and_kept_byte_for_byte_when_a_chapter_is_renamed(self):
        path, padded = self.png_movie()
        document = self.saver.read(path)[0]
        found = [c.get('picture') for c in document['editions'][0]['chapters']]
        self.assertTrue(all(found), 'a PNG picture track is read as no pictures')
        self.assertEqual([p['format'] for p in found], ['png'] * 3)
        self.assertEqual([(p['width'], p['height']) for p in found], [(320, 180)] * 3)

        def rename(doc):
            doc['editions'][0]['chapters'][1]['names'][0]['name'] = 'Renamed'
        self.saver.save(path, rename)
        self.assertEqual([sha(d) for d in self.held(path)], [sha(d) for d in padded])
        self.assertEqual(self.sample_entry(path), b'png ')
        self.assertEqual(self.saver.read(path)[0]['editions'][0]['chapters'][1]['names'][0]['name'], 'Renamed')

    def test_a_jpeg_picture_beside_png_ones_is_made_png_and_the_check_says_so_before_saving(self):
        # Superseded: this was a refusal. A JPEG the person chose is now made PNG (see test_chapter_pictures_audio_formats).
        path, padded = self.png_movie()

        def mixed(doc):
            doc['editions'][0]['chapters'][0]['picture'] = pictures.store(self.saver.pictures, self.jpegs[0], 'file')
        document, info = self.saver.read(path)
        mixed(document)
        result = chapter_files.check_job({'source': str(path), 'document': document, 'pictureFolder': str(self.saver.pictures)},
                                         self.saver.tools)
        self.assertNotIn('picture-formats-mixed', [p['code'] for p in result['problems']])
        self.assertFalse(result['hasErrors'])
        self.assertTrue(any('made PNG' in note for note in result['notes']), result['notes'])
        self.saver.save(path, mixed)
        got = self.held(path)
        self.assertEqual([sha(d) for d in got[1:]], [sha(d) for d in padded[1:]])
        self.assertTrue(got[0][:8] == pictures.PNG_SIGNATURE)

    # Pictures over 2 MB ---------------------------------------------------------------------------------------
    def test_a_chapter_picture_over_2_mb_in_an_mp4_family_file_survives_a_rename(self):
        self.assertGreater(len(self.big), pictures.MAX_BYTES)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                path = chapter_files_flat(self.folder, self.base, f'big.{extension}')
                document = self.saver.read(path)[0]
                rows, languages = chapter_save.intended_rows(document, extension)
                chapter_mp4.write_chapters(path, rows, languages, None, None, None, [self.big, self.jpegs[1], self.jpegs[2]])
                self.assertEqual(sha(self.held(path)[0]), sha(self.big))
                shown = self.saver.read(path)[0]['editions'][0]['chapters']
                self.assertIsNotNone(shown[0].get('picture'), 'a picture over 2 MB is read as no picture')

                def rename(doc):
                    doc['editions'][0]['chapters'][2]['names'][0]['name'] = 'Renamed'
                self.saver.save(path, rename)
                self.assertEqual([sha(d) for d in self.held(path)], [sha(self.big), sha(self.jpegs[1]), sha(self.jpegs[2])])

    def test_a_chapter_picture_over_2_mb_in_an_mp3_survives_a_rename(self):
        path = self.folder / 'big.mp3'
        listing = self.folder / 'seed.ffmeta'
        listing.write_text(';FFMETADATA1\n' + ''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in THREE))
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-i', listing, '-map',
                  '0:a', '-map_chapters', '1', '-c:a', 'libmp3lame', '-id3v2_version', '3', self.folder / 'seed.mp3')
        rows = [(s * 1_000_000, e * 1_000_000, t) for s, e, t in THREE]
        chapter_sound.write_mp3(self.folder / 'seed.mp3', path, rows, None, None, [self.big, None, self.jpegs[2]])
        shown = self.saver.read(path)[0]['editions'][0]['chapters']
        self.assertIsNotNone(shown[0].get('picture'), 'a picture over 2 MB is read as no picture')

        def rename(doc):
            doc['editions'][0]['chapters'][1]['names'][0]['name'] = 'Renamed'
        self.saver.save(path, rename)
        found = chapter_sound.read_chapters(chapter_sound.tag_head(path))
        self.assertEqual([sha(i['picture']) if i['picture'] else None for i in found],
                         [sha(self.big), None, sha(self.jpegs[2])])


def chapter_files_flat(folder, base, name='flat.mov'):
    return fx.flat_mp4(folder, name, THREE, source=base)


if __name__ == '__main__':
    unittest.main()
