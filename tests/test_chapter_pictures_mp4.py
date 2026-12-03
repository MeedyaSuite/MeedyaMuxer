# Chapter pictures in MP4, M4A and MOV: a hidden picture track named in the chapter reference (CP2, D-125).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and pictures only; real FFmpeg and MKVToolNix; Apple's reader (read only) where swiftc exists. The
Trash is a folder. Nothing is played and no app is launched."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_apple
import chapter_files
import chapter_fixtures as fx
import chapter_mp4
import chapter_pictures as pictures
import chapter_save
import chapter_saving as saving
import chapters
import media_fixtures as media
import mp4_edits
import library_metadata as library
import web_optimised

NS = chapters.NS
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


def name(text, language='en'):
    return {'name': text, 'language': language}


def make_jpeg(folder, filename, colour):
    path = Path(folder) / filename
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', '-q:v', '3', str(path)], check=True)
    return path.read_bytes()


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class PictureTrack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    def setUp(self):
        PictureTrack.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def flat(self, filename='flat.mp4', front=False):
        path = fx.flat_mp4(self.folder, filename, THREE, source=self.base)
        if front:
            self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        return path

    def give(self, indexes):
        """A change that gives chapters (by position) their picture, from the generated pictures."""
        def change(document):
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                if position in indexes:
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file', f'p{position}.jpg')
        return change

    def held(self, path):
        with open(path, 'rb') as file:
            _, _, movie = library.mp4_movie_index(file)
            return chapter_files.mp4_chapter_pictures(file, movie)

    def probe_titles(self, path):
        data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                         capture_output=True, text=True).stdout)
        return [c['tags']['title'] for c in data['chapters']]

    # Writing -----------------------------------------------------------------------------------------------
    def test_pictures_are_written_for_each_format_and_read_back_byte_for_byte(self):
        for extension in ('mp4', 'm4a', 'mov'):
            for front in (False, True):
                with self.subTest(extension=extension, front=front):
                    path = self.flat(f'p-{front}.{extension}', front=front)
                    self.saver.save(path, self.give({0, 1, 2}))
                    self.assertEqual(self.held(path), self.jpegs)
                    self.assertEqual(self.probe_titles(path), ['Intro', 'Main', 'End'])
                    document = self.saver.read(path)[0]
                    shown = [chapter['picture']['origin'] for chapter in document['editions'][0]['chapters']]
                    self.assertEqual(shown, ['kept'] * 3)
                    self.assertEqual(self.saver.leftovers(path), [])

    def test_the_picture_track_is_hidden_named_in_chap_and_the_main_text_track_stays_last(self):
        path = self.flat('layout.mp4')
        self.saver.save(path, self.give({0, 1, 2}))
        movie = mp4_edits.read_movie(path)
        text, images, referring, tracks = chapter_mp4.plan_all(movie)
        self.assertEqual((len(text), len(images)), (1, 1))
        flags = struct.unpack_from('>I', tracks[images[0]][b'tkhd'])[0] & 0xFFFFFF
        self.assertEqual(flags & 1, 0, 'the picture track is not enabled')
        chap = dict(library.atoms(tracks[referring[0]][b'tref']))[b'chap']
        named = list(struct.unpack(f'>{len(chap) // 4}I', chap))
        self.assertEqual(named, images + text)   # the picture track first, the main text track last (D-121)

    def test_add_replace_and_remove_pictures(self):
        path = self.flat('edit.mp4')
        self.saver.save(path, self.give({0, 1, 2}))

        def replace(document):
            document['editions'][0]['chapters'][1]['picture'] = pictures.store(self.saver.pictures, self.jpegs[0], 'file')
        self.saver.save(path, replace)
        self.assertEqual(self.held(path), [self.jpegs[0], self.jpegs[0], self.jpegs[2]])

        def remove(document):
            for chapter in document['editions'][0]['chapters']:
                chapter.pop('picture', None)
        self.saver.save(path, remove)
        self.assertEqual(self.held(path), [])
        movie = mp4_edits.read_movie(path)
        self.assertEqual(chapter_mp4.plan_all(movie)[1], [])
        self.assertEqual(self.probe_titles(path), ['Intro', 'Main', 'End'])

    def test_the_old_picture_bytes_are_zeroed_and_nothing_else_moves(self):
        path = self.flat('zero.mp4', front=True)
        self.saver.save(path, self.give({0, 1, 2}))
        first = path.read_bytes()
        self.saver.save(path, lambda d: [c.pop('picture', None) for c in d['editions'][0]['chapters']])
        second = path.read_bytes()
        self.assertEqual(second.count(self.jpegs[0][:64]), 0, 'a removed picture does not linger in the file')
        self.assertIn(self.jpegs[0][:64], first)

    def test_the_media_data_and_other_tracks_are_unchanged(self):
        path = self.flat('media.mp4', front=True)
        before = chapter_mp4.other_tracks(path)
        self.saver.save(path, self.give({0, 1, 2}))
        self.assertEqual(chapter_mp4.other_tracks(path), before)
        self.assertEqual(self.probe_titles(path), ['Intro', 'Main', 'End'])

    def test_a_file_with_pictures_is_read_edited_and_written_without_losing_them(self):
        path = self.flat('keep.mp4')
        self.saver.save(path, self.give({0, 1, 2}))
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Renamed')))
        self.assertEqual(self.held(path), self.jpegs)
        self.assertEqual(self.probe_titles(path), ['Renamed', 'Main', 'End'])

    def test_a_picture_track_that_does_not_match_is_still_refused(self):
        path = self.flat('odd.mp4')
        self.saver.save(path, self.give({0, 1, 2}))
        movie = mp4_edits.read_movie(path)
        text, images, _, tracks = chapter_mp4.plan_all(movie)
        data = bytearray(path.read_bytes())
        # make the sample count of the picture track differ from the chapter count (stsz sample count 3 to 2)
        stsz = [i for i in range(len(data)) if data.startswith(b'stsz', i)][-1]   # the picture track is written last
        struct.pack_into('>I', data, stsz + 12, 2)
        path.write_bytes(bytes(data))
        with self.assertRaisesRegex(ValueError, 'keeps its chapters as pictures'):
            chapter_mp4.plan_all(mp4_edits.read_movie(path))

    def test_stopping_at_each_stage_leaves_the_original_unchanged(self):
        path = self.flat('stop.mp4')
        before = saving.sha(path)
        stages = ((chapter_save, 'staged_copy'), (chapter_mp4, 'write_chapters'), (chapter_save, 'verify_quicktime'),
                  (chapter_save, 'verify_pictures'))
        for module, attribute in stages:
            with self.subTest(stage=attribute):
                with patch.object(module, attribute, side_effect=ValueError('Stopped at your request.')):
                    with self.assertRaises(ValueError):
                        self.saver.save(path, self.give({0, 1, 2}))
                self.assertEqual(saving.sha(path), before)
                self.assertEqual(self.saver.leftovers(path), [])

    def test_a_missing_or_changed_picture_stops_the_save_before_any_work(self):
        path = self.flat('gone.mp4')
        before = saving.sha(path)

        def change(document):
            self.give({0, 1, 2})(document)
            chapters_ = document['editions'][0]['chapters']
            pictures.store_path(self.saver.pictures, chapters_[1]['picture']['sha256']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed since it was chosen'):
            self.saver.save(path, change)
        self.assertEqual(saving.sha(path), before)

    # Checks ------------------------------------------------------------------------------------------------
    def test_a_mix_of_pictured_and_picture_less_chapters_is_an_error_with_a_fix(self):
        path = self.flat('mixed.mp4')
        document, info = self.saver.read(path)
        self.give({0})(document)
        problems = chapters.check(document, 'mp4', info['duration'], info['frameNs'])
        mixed = [p for p in problems if p['code'] == 'mixed-pictures']
        self.assertEqual([p['level'] for p in mixed], ['error'])
        self.assertEqual(mixed[0]['fix'], 'first-frames')
        sound = chapters.check(document, 'm4a', info['duration'], None)
        self.assertEqual([p['fix'] for p in sound if p['code'] == 'mixed-pictures'], ['remove-pictures'])
        with self.assertRaisesRegex(ValueError, 'Some chapters have a picture'):
            self.saver.save(path, self.give({0}))
        chapters.apply_fix(document, mixed[0] | {'fix': 'remove-pictures'})
        self.assertFalse(any(c.get('picture') for c in document['editions'][0]['chapters']))

    def test_the_other_checks_and_the_loss_items(self):
        document = chapters.from_matroska_xml(fx.RICH)
        for *_, chapter, _ in chapters.every_chapter(document):
            chapter['picture'] = {'sha256': 'a' * 64, 'width': 320, 'height': 180, 'bytes': 100, 'origin': 'file',
                                  'label': ''}
        total = sum(1 for _ in chapters.every_chapter(document))
        for output in ('mkv', 'webm', 'flac', 'ogg'):
            phrases, _ = chapters.losses_for(document, output)
            self.assertEqual(sum(p.startswith('chapter picture:') for p in phrases), total, output)
            self.assertIn('pictures-not-kept', [p['code'] for p in chapters.check(document, output)])
        phrases, _ = chapters.losses_for(document, 'mp4')
        kept = sum(1 for _ in document['editions'][0]['chapters'])
        self.assertEqual(sum(p.startswith('chapter picture:') for p in phrases), total - kept)
        problems = chapters.check(document, 'mp4')
        self.assertTrue(any(p['code'] == 'picture-not-kept' for p in problems))
        big = chapters.from_matroska_xml(fx.RICH)
        big['editions'][0]['chapters'][0]['picture'] = {'sha256': 'b' * 64, 'width': 1, 'height': 1,
                                                        'bytes': 60_000_000, 'origin': 'file', 'label': ''}
        self.assertIn('pictures-large', [p['code'] for p in chapters.check(big, 'mp3')])

    # Apple's reader -----------------------------------------------------------------------------------------
    @unittest.skipUnless(chapter_apple.available(), "swiftc is needed for Apple's reader")
    def test_apple_returns_the_exact_artwork_in_each_format(self):
        for extension in ('mp4', 'm4a', 'mov'):
            with self.subTest(extension=extension):
                path = self.flat(f'apple.{extension}')
                self.saver.save(path, self.give({0, 1, 2}))
                art = chapter_apple.artwork(path)
                locale = next(iter(art))
                self.assertEqual([(title, size) for title, (_, size) in art[locale]],
                                 [('Intro', len(self.jpegs[0])), ('Main', len(self.jpegs[1])), ('End', len(self.jpegs[2]))])
                self.assertEqual([digest for _, (digest, _) in art[locale]],
                                 [hashlib.sha256(data).hexdigest() for data in self.jpegs])


if __name__ == '__main__':
    unittest.main()
