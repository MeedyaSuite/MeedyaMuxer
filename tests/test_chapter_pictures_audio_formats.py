# Chapter pictures when the audio of a file is saved as M4A, FLAC and the other audio formats, and PNG pictures (D-125).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and pictures only; real FFmpeg and MKVToolNix."""
import copy
from pathlib import Path
import shutil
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
import chapter_saving as saving
import library_metadata as library
import media_fixtures as media
import remux_helper as worker
from test_chapter_pictures_outputs import THREE, make_jpeg

QUIET = lambda *a, **k: None


def make_png(folder, filename, colour):
    path = Path(folder) / filename
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', str(path)], check=True)
    return path.read_bytes()


def held(path):
    with open(path, 'rb') as file:
        _, _, movie = library.mp4_movie_index(file)
        return chapter_files.mp4_chapter_pictures(file, movie)


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class AudioFormats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', c) for i, c in enumerate(('red', 'green', 'blue'))]
        cls.cover = cls.root / 'cover.jpg'
        make_jpeg(cls.root, 'cover.jpg', 'yellow')

    def setUp(self):
        AudioFormats.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def pictured(self, name, audio_only):
        """A file with three chapters, three chapter pictures and cover art, with the extension (M4B by renaming)."""
        suffix = Path(name).suffix
        plain = fx.flat_mp4(self.folder, 'plain' + ('.m4a' if audio_only else '.mp4'), THREE, source=self.base)
        covered = self.folder / ('covered' + ('.m4a' if audio_only else '.mp4'))
        maps = ['-map', '0:a'] if audio_only else ['-map', '0:v', '-map', '0:a']
        cover = '-disposition:v:0' if audio_only else '-disposition:v:1'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', plain, '-i', self.cover, *maps, '-map', '1',
                  '-c', 'copy', cover, 'attached_pic', '-map_chapters', '0', covered)

        def change(document):
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
        self.saver.save(covered, change)
        target = self.folder / name
        if covered != target:
            shutil.copy(covered, target)
        return target

    def test_m4a_m4b_and_mp4_sources_keep_their_chapter_pictures_in_an_m4a(self):
        for name, audio_only in (('a.m4a', True), ('b.m4b', True), ('c.mp4', False)):
            with self.subTest(name=name):
                source = self.pictured(name, audio_only)
                self.assertEqual(held(source), self.jpegs)
                out = self.folder / f'{name}-out.m4a'
                lines = []
                worker.export_audio(source, out, lines.append)
                self.assertEqual(held(out), self.jpegs, lines)
                titles = [c['names'][0]['name'] for c in self.saver.read(out)[0]['editions'][0]['chapters']]
                self.assertEqual(titles, ['Intro', 'Main', 'End'])
                covers = [s for s in worker.probe(out)['streams'] if s.get('disposition', {}).get('attached_pic')]
                self.assertEqual(len(covers), 1)

    def test_a_format_that_cannot_hold_the_pictures_lists_them_before_and_after(self):
        source = self.pictured('d.m4a', True)
        movie = worker.probe(source)
        # Before: the prediction for each audio format. (FLAC needs a FLAC track, so it is the wording that is shared.)
        self.assertEqual(worker.audio_chapter_picture_left_out(source, '.m4a', movie), [])
        for extension in ('.mp3', '.flac', '.ogg'):
            self.assertEqual(worker.audio_chapter_picture_left_out(source, extension, movie), ['3 chapter picture(s)'])
        # After: a FLAC save of FLAC sound in an MP4 that has the same chapter pictures says what it left out.
        flac = fx.flat_mp4(self.folder, 'f.mp4', THREE, source=self.base)
        flac2 = self.folder / 'f2.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', flac, '-map', '0:a', '-c:a', 'flac', '-strict', '-2',
                  '-map_chapters', '0', flac2)

        def change(document):
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
        self.saver.save(flac2, change)
        flac = flac2
        out, lines = self.folder / 'f.flac', []
        worker.export_audio(flac, out, lines.append)
        self.assertTrue(any('Left out' in line and '3 chapter picture(s)' in line for line in lines), lines)
        choices = worker.audio_format_choices(worker.probe(flac), flac)[1]
        self.assertIn('3 chapter picture(s)', choices['FLAC'])


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class PngPictures(unittest.TestCase):
    """A file whose chapter pictures are PNG takes new pictures as PNG, and the check says what the save will do."""
    @classmethod
    def setUpClass(cls):
        import picture_fixtures
        picture_fixtures.helper()   # a chosen picture file is read by the picture helper (D-131)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.pngs = [make_png(cls.root, f's{i}.png', c) for i, c in enumerate(('red', 'green', 'blue'))]
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', c) for i, c in enumerate(('red', 'green', 'blue'))]

    def setUp(self):
        PngPictures.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def make(self, pictures_list):
        src = fx.flat_mp4(self.folder, 'src.mp4', THREE, source=self.base)
        rows = [(s * 1_000_000, e * 1_000_000, {'und': n}) for s, e, n in THREE]
        chapter_mp4.write_chapters(src, rows, ['und'], pictures=pictures_list)
        return src

    @staticmethod
    def add_chapter(document):
        chapters_ = document['editions'][0]['chapters']
        new = copy.deepcopy(chapters_[-1])
        new.update(uid=0, start=3_000_000_000, end=None, names=[{'name': 'Added', 'language': 'en'}], picture=None)
        chapters_.append(new)

    def job(self, src, document, automatic):
        return {'source': str(src), 'document': document, 'pictureFolder': str(self.saver.pictures),
                'automaticPictures': automatic}

    def test_a_chapter_added_to_a_png_pictured_file_gets_a_png_and_the_check_said_so(self):
        for automatic in (True, False):
            with self.subTest(automatic=automatic):
                self.folder = self.root / f'png-{automatic}'
                self.folder.mkdir(exist_ok=True)
                self.saver = saving.Saver(self.folder)
                src = self.make(self.pngs)
                document, _ = self.saver.read(src)
                self.add_chapter(document)
                check = chapter_files.check_job(self.job(src, document, automatic), fx.TOOLS)
                codes = [p['code'] for p in check['problems']]
                if automatic:
                    # What the check promises is exactly what the save does.
                    self.assertNotIn('picture-formats-mixed', codes)
                    self.assertTrue(any('1 chapter picture(s) will be added' in n and 'PNG' in n for n in check['notes']),
                                    check['notes'])
                    self.saver.save(src, self.add_chapter, automaticPictures=True)
                    got = held(src)
                    self.assertEqual(got[:3], self.pngs)
                    self.assertEqual(len(got), 4)
                    self.assertTrue(got[3].startswith(pictures.PNG_SIGNATURE))
                else:
                    # A picture is still missing for the new chapter: that stays shown in the check, not found at save.
                    self.assertIn('mixed-pictures', codes)

    def test_a_chosen_jpeg_beside_png_pictures_is_made_png_and_the_check_says_so(self):
        src = self.make(self.pngs)
        jpeg = self.folder / 'j.jpg'
        jpeg.write_bytes(self.jpegs[0])
        chosen = pictures.convert_image(str(jpeg), str(self.saver.pictures), True, fx.TOOLS)
        self.assertEqual(chosen['format'], 'jpeg')

        def replace(document):
            document['editions'][0]['chapters'][1]['picture'] = chosen
        document, _ = self.saver.read(src)
        replace(document)
        check = chapter_files.check_job(self.job(src, document, False), fx.TOOLS)
        self.assertNotIn('picture-formats-mixed', [p['code'] for p in check['problems']])
        self.assertTrue(any('made PNG' in n for n in check['notes']), check['notes'])
        self.saver.save(src, replace)
        got = held(src)
        self.assertEqual(got[0], self.pngs[0])
        self.assertEqual(got[2], self.pngs[2])
        self.assertTrue(got[1].startswith(pictures.PNG_SIGNATURE) and got[1] != self.pngs[1])

    def test_a_jpeg_pictured_file_is_unchanged(self):
        src = self.make(self.jpegs)
        self.saver.save(src, self.add_chapter, automaticPictures=True)
        got = held(src)
        self.assertEqual(got[:3], self.jpegs)
        self.assertEqual(len(got), 4)
        self.assertTrue(got[3].startswith(b'\xff\xd8\xff'))
        self.assertEqual(pictures.format_plan({'editions': []}), ([], None))


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class FramesThatCannotBeTaken(unittest.TestCase):
    """A B-frame MP4 with no edit list: some first frames cannot be taken exactly. The check says so, and the save then
    saves the chapters without automatic pictures instead of refusing the whole save."""
    def test_the_check_predicts_the_skipped_pictures_and_the_save_does_not_refuse(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            src = folder / 'noeditlist.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      "color=c=black:s=320x180:r=25:d=2,geq=lum='mod(N*13,200)+20':cb=128:cr=128",
                      '-c:v', 'libx264', '-bf', '3', '-g', '10', '-use_editlist', '0', src)
            rows = [(0, 440_000_000, {'und': 'A'}), (440_000_000, 1_000_000_000, {'und': 'B'}),
                    (1_000_000_000, 2_000_000_000, {'und': 'C'})]
            chapter_mp4.write_chapters(src, rows, ['und'])
            (folder / 'sv').mkdir()
            saver = saving.Saver(folder / 'sv')
            document, _ = saver.read(src)
            check = chapter_files.check_job({'source': str(src), 'document': document,
                                             'pictureFolder': str(saver.pictures), 'automaticPictures': True}, fx.TOOLS)
            codes = [p['code'] for p in check['problems']]
            self.assertIn('automatic-pictures-skipped', codes)
            self.assertFalse(check['hasErrors'])
            self.assertFalse(any('will be added' in note for note in check['notes']), check['notes'])

            def rename(doc):
                doc['editions'][0]['chapters'][0]['names'][0]['name'] = 'Renamed'
            saver.save(src, rename, automaticPictures=True)
            self.assertEqual(held(src), [])
            self.assertEqual(saver.read(src)[0]['editions'][0]['chapters'][0]['names'][0]['name'], 'Renamed')


if __name__ == '__main__':
    unittest.main()
