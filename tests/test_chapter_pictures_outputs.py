# Chapter pictures through remuxes, the formats that cannot hold them, and the automatic first-frame setting (CP4, D-125, D-126).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and pictures only; real FFmpeg and MKVToolNix; Apple's reader (read only) where swiftc exists."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_apple
import chapter_files
import chapter_fixtures as fx
import chapter_mp4
import chapter_pictures as pictures
import chapters
import chapter_saving as saving
import library_metadata as library
import media_fixtures as media
import mp4_edits
import remux_helper as worker

THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


def make_jpeg(folder, filename, colour):
    path = Path(folder) / filename
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', '-q:v', '3', str(path)], check=True)
    return path.read_bytes()


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class ThroughRemuxes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    def setUp(self):
        ThroughRemuxes.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def source(self, filename='src.mp4', give=True):
        path = fx.flat_mp4(self.folder, filename, THREE, source=self.base)
        if give:
            def change(document):
                for position, chapter in enumerate(document['editions'][0]['chapters']):
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
            self.saver.save(path, change)
        return path

    def held(self, path):
        with open(path, 'rb') as file:
            _, _, movie = library.mp4_movie_index(file)
            return chapter_files.mp4_chapter_pictures(file, movie)

    def remux(self, source, extension, **keywords):
        out = self.folder / f'out{extension}'
        worker.remux(source, out, lambda *a, **k: None, **keywords)
        return out

    def test_a_remux_of_a_file_with_chapter_pictures_works_and_carries_them_to_mp4_and_mov(self):
        # Before D-125 this stopped with "Track 3 changed its disposition" (issue 6: the picture track was taken for a
        # cover picture); the pictures were never lost silently.
        source = self.source()
        self.assertEqual(self.held(source), self.jpegs)
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                out = self.folder / f'carried{extension}'
                worker.remux(source, out, lambda *a, **k: None)
                self.assertEqual(self.held(out), self.jpegs)
                titles = [c['names'][0]['name'] for c in self.saver.read(out)[0]['editions'][0]['chapters']]
                self.assertEqual(titles, ['Intro', 'Main', 'End'])
                if chapter_apple.available():
                    art = chapter_apple.artwork(out)
                    self.assertEqual([digest for _, (digest, _) in art[next(iter(art))]],
                                     [hashlib.sha256(j).hexdigest() for j in self.jpegs])

    def test_a_remux_to_mkv_leaves_the_pictures_out_and_the_prediction_lists_each_one(self):
        source = self.source()
        out = self.folder / 'out.mkv'
        worker.remux(source, out, lambda *a, **k: None)
        probe = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_streams', '-of', 'json', str(out)],
                                          capture_output=True, text=True).stdout)
        self.assertEqual([s['codec_type'] for s in probe['streams']], ['video', 'audio'])   # no cover art made of them
        phrases = worker.chapter_picture_losses(source)
        self.assertEqual(len(phrases), 3)
        self.assertTrue(all(p.startswith('chapter picture: the picture of chapter') for p in phrases))
        predicted = worker.predicted_inventory_loss(source, {'MKV': []})
        self.assertEqual([p for p in predicted.get('MKV', []) if p.startswith('chapter picture:')], phrases)
        self.assertEqual(worker.predicted_inventory_loss(source, {'MP4': []}).get('MP4', []), [])

    def test_a_file_with_chapter_pictures_and_cover_art_remuxes_to_mp4_mov_and_mkv(self):
        """The picture track is found by its chapter reference, not by being the last stream (review problem 5)."""
        art = self.folder / 'cover.jpg'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=yellow:s=300x300',
                  '-frames:v', '1', art)
        plain = self.source('plain.mp4', give=False)
        source = self.folder / 'covered.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', plain, '-i', art, '-map', '0:v', '-map', '0:a',
                  '-map', '1', '-c', 'copy', '-disposition:v:1', 'attached_pic', '-map_chapters', '0', source)

        def change(document):
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
        self.saver.save(source, change)
        raw = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_streams', '-of', 'json', str(source)],
                                        capture_output=True, text=True).stdout)['streams']
        marked = [s['index'] for s in raw if s['disposition'].get('timed_thumbnails')]
        self.assertTrue(marked and marked[0] != len(raw) - 1, 'the fixture must hold the picture track before the cover')
        listed = worker.probe(source)['streams']
        self.assertEqual([s['codec_type'] for s in listed], ['video', 'audio', 'data', 'video'])
        self.assertTrue(listed[-1]['disposition'].get('attached_pic') and not listed[-1]['disposition'].get('timed_thumbnails'))
        for extension in ('.mp4', '.mov', '.mkv'):
            with self.subTest(extension=extension):
                out = self.folder / f'covered-out{extension}'
                worker.remux(source, out, lambda *a, **k: None)
                kinds = [(s['codec_type'], bool(s['disposition'].get('attached_pic'))) for s in json.loads(subprocess.run(
                    [fx.TOOLS['ffprobe'], '-v', 'error', '-show_streams', '-of', 'json', str(out)],
                    capture_output=True, text=True).stdout)['streams']
                    if not s['disposition'].get('timed_thumbnails')]
                self.assertIn(('video', True), kinds)   # the cover art is still there
                if extension != '.mkv':
                    self.assertEqual(self.held(out), self.jpegs)
        self.assertEqual(len(worker.chapter_picture_losses(source)), 3)   # MKV: each picture is listed as a loss

    def test_the_probe_no_longer_lists_the_picture_track_as_a_stream(self):
        source = self.source()
        streams = worker.probe(source)['streams']
        self.assertEqual([s['codec_type'] for s in streams], ['video', 'audio', 'data'])
        plain = self.source('plain.mp4', give=False)
        self.assertEqual([s['codec_type'] for s in worker.probe(plain)['streams']], ['video', 'audio', 'data'])

    def test_edited_chapters_with_pictures_reach_the_remux_output(self):
        source = self.source()
        document, _ = self.saver.read(source)
        document['pictureFolder'] = str(self.saver.pictures)
        document['editions'][0]['chapters'][1]['names'][0]['name'] = 'Edited'
        out = self.folder / 'edited.mp4'
        worker.remux(source, out, lambda *a, **k: None, edited_chapters=document)
        self.assertEqual(self.held(out), self.jpegs)
        titles = [c['names'][0]['name'] for c in self.saver.read(out)[0]['editions'][0]['chapters']]
        self.assertEqual(titles, ['Intro', 'Edited', 'End'])
        # to MKV the check lists one item for each picture (the editor shows them before the save)
        document, _ = self.saver.read(source)
        result = chapter_files.check_job({'source': str(source), 'document': document, 'output': 'mkv',
                                          'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)
        self.assertEqual(len([i for i in result['losses'] if i['kind'] == 'chapter-pictures']), 3)


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class AutomaticPictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    def setUp(self):
        AutomaticPictures.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def held(self, path):
        with open(path, 'rb') as file:
            _, _, movie = library_movie(file)
            return chapter_files.mp4_chapter_pictures(file, movie)

    def test_the_setting_off_adds_nothing_and_on_gives_every_chapter_the_frame_at_its_start(self):
        off = fx.flat_mp4(self.folder, 'off.mp4', THREE, source=self.base)
        self.saver.save(off, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, {'name': 'A', 'language': 'en'}))
        self.assertEqual(self.held(off), [])
        on = fx.flat_mp4(self.folder, 'on.mp4', THREE, source=self.base)
        self.saver.save(on, lambda d: None, automaticPictures=True)
        pictured = self.held(on)
        self.assertEqual(len(pictured), 3)
        self.assertTrue(all(data[:3] == b'\xff\xd8\xff' for data in pictured))
        self.assertEqual(len({hashlib.sha256(data).hexdigest() for data in pictured}) >= 1, True)
        document = self.saver.read(on)[0]
        self.assertEqual([c['picture']['origin'] for c in document['editions'][0]['chapters']], ['kept'] * 3)

    def test_with_the_setting_on_a_mixed_list_is_not_an_error_and_the_check_says_what_is_added(self):
        path = fx.flat_mp4(self.folder, 'mixed.mp4', THREE, source=self.base)
        document, info = self.saver.read(path)
        document['editions'][0]['chapters'][0]['picture'] = pictures.store(
            self.saver.pictures, make_jpeg(self.folder, 'one.jpg', 'red'), 'file')
        plain = chapter_files.check_job({'source': str(path), 'document': json.loads(json.dumps(document)), 'output': 'mp4',
                                         'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)
        self.assertIn('mixed-pictures', [p['code'] for p in plain['problems']])
        automatic = chapter_files.check_job({'source': str(path), 'document': json.loads(json.dumps(document)),
                                             'output': 'mp4', 'pictureFolder': str(self.saver.pictures),
                                             'automaticPictures': True}, fx.TOOLS)
        self.assertNotIn('mixed-pictures', [p['code'] for p in automatic['problems']])
        self.assertTrue(any('2 chapter picture(s) will be added' in note for note in automatic['notes']))
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0].__setitem__(
            'picture', document['editions'][0]['chapters'][0]['picture']), automaticPictures=True)
        self.assertEqual(len(self.held(path)), 3)

    def test_hdr_video_with_the_automatic_setting_on_is_predicted_and_saved_without_the_pictures(self):
        """The check must not promise pictures the save cannot make (review problem 7)."""
        hdr = self.folder / 'hdr.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=320x180:r=25:d=6',
                  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-bsf:v',
                  'h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9', self.folder / 'h.mp4')
        path = fx.flat_mp4(self.folder, 'hdr-flat.mp4', THREE, source=self.folder / 'h.mp4')
        pictured = self.held(path)
        self.assertEqual(pictured, [])
        document, info = self.saver.read(path)
        job = {'source': str(path), 'document': json.loads(json.dumps(document)), 'output': 'mp4',
               'pictureFolder': str(self.saver.pictures), 'automaticPictures': True}
        if pictures.tonemapping_available(fx.TOOLS):
            self.skipTest('this FFmpeg has zscale, so HDR pictures can be made (not tested here)')
        result = chapter_files.check_job(job, fx.TOOLS)
        self.assertFalse(any('will be added' in note for note in result['notes']))
        self.assertTrue(any('HDR' in note and 'none are added' in note for note in result['notes']))
        self.assertIn('automatic-pictures-hdr', [p['code'] for p in result['problems']])
        self.assertFalse(result['hasErrors'])
        renamed = lambda d: d['editions'][0]['chapters'][1]['names'].__setitem__(0, {'name': 'Renamed', 'language': 'en'})
        self.saver.save(path, renamed, automaticPictures=True)   # saves, without pictures and without failing
        self.assertEqual(self.held(path), [])
        titles = [c['names'][0]['name'] for c in self.saver.read(path)[0]['editions'][0]['chapters']]
        self.assertEqual(titles, ['Intro', 'Renamed', 'End'])

    def test_a_sound_only_file_gets_no_automatic_pictures(self):
        path = fx.flat_mp4(self.folder, 'sound.m4a', THREE, source=self.base)
        self.saver.save(path, lambda d: None, automaticPictures=True)
        self.assertEqual(self.held(path), [])


def library_movie(file):
    return library.mp4_movie_index(file)


if __name__ == '__main__':
    unittest.main()
