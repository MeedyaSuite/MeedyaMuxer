# Smaller faults of chapter pictures found in review: odd file names, big transparent pictures, left-behind folders,
# an oversized ID3 tag, and the message for 'fra'.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only; real FFmpeg, FFprobe and sips. Nothing is played. HOME and TMPDIR should be scratch folders."""
import glob
from pathlib import Path
import struct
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
import language_tags
import media_fixtures as media
import remux_helper as worker

THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


def left_behind():
    return set(glob.glob(str(Path(tempfile.gettempdir()) / 'meedya-chapter-pictures-*')))


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SmallerFaults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import picture_fixtures
        picture_fixtures.helper()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        picture = cls.root / 'p.jpg'
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=320x180',
                        '-frames:v', '1', '-q:v', '3', str(picture)], check=True)
        cls.jpeg = picture.read_bytes()

    def setUp(self):
        SmallerFaults.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def transparent_png(self, name, size='64x64'):
        path = self.folder / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c=white@0.5:s={size},format=rgba',
                        '-frames:v', '1', str(path)], check=True)
        return path

    def test_a_picture_file_whose_name_holds_a_percent_d_is_read_as_one_picture(self):
        path = self.folder / 'shot-%d.png'
        path.write_bytes(self.transparent_png('plain.png').read_bytes())   # FFmpeg would write a name like this as a sequence
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x64', '-frames:v',
                        '1', str(self.folder / 'shot-1.png')], check=True)   # the file FFmpeg would take for shot-%d.png
        picture = pictures.convert_image(path, self.folder / 'store', False, fx.TOOLS)
        self.assertEqual((picture['width'], picture['height']), (64, 64))
        shown = self.folder / 'shown.jpg'
        shown.write_bytes(pictures.load(self.folder / 'store', picture))
        grey = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(shown), '-vf', 'scale=1:1,format=gray', '-f', 'rawvideo',
                               '-'], capture_output=True).stdout[0]
        self.assertGreater(grey, 100)   # the half-transparent white picture on black (about 128), not the red one (about 76)

    def test_a_transparent_picture_is_scaled_while_it_is_decoded(self):
        path = self.transparent_png('wide.png', '3000x200')
        picture = pictures.convert_image(path, self.folder / 'store', True, fx.TOOLS)
        self.assertEqual(picture['width'], 2160)   # D-129; and the picture helper scales while decoding, so no flatten-then-scale

    def test_reading_chapters_leaves_no_temporary_picture_folder_behind(self):
        before = left_behind()
        path = fx.flat_mp4(self.folder, 'a.mp4', THREE, source=self.base)
        self.saver.save(path, lambda d: [c.__setitem__('picture', pictures.store(self.saver.pictures, self.jpeg, 'file'))
                                         for c in d['editions'][0]['chapters']])
        document, notes = chapter_files.read_mp4(path)   # no folder given: described only
        self.assertTrue(all(c.get('picture') for c in document['editions'][0]['chapters']))
        self.assertEqual(len(worker.chapter_picture_losses(path)), 3)
        chapter_files.read_document(path, fx.TOOLS)
        out = self.folder / 'out.mov'
        worker.remux(path, out, lambda *a, **k: None)   # carries the pictures, with a folder of its own
        with open(out, 'rb') as file:
            from library_metadata import mp4_movie_index
            self.assertEqual(len(chapter_files.mp4_chapter_pictures(file, mp4_movie_index(file)[2])), 3)
        self.assertEqual(left_behind() - before, set())

    def test_an_id3_tag_over_256_mb_is_refused_before_it_is_read(self):
        path = self.folder / 'huge.mp3'
        size = 260_000_000   # a version 2.4 size is 28 bits: 268 MB at most
        syncsafe = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
        path.write_bytes(b'ID3\x04\x00\x00' + syncsafe + b'\0' * 100)
        with self.assertRaisesRegex(ValueError, '256 MB'):
            chapter_sound.tag_head(path)

    def test_a_three_letter_code_with_a_two_letter_tag_says_which_tag_to_use(self):
        with self.assertRaisesRegex(ValueError, r'registered tag for this language is "fr"'):
            language_tags.parse('fra')
        with self.assertRaisesRegex(ValueError, 'not a language in the IANA registry'):
            language_tags.parse('zzz')


if __name__ == '__main__':
    unittest.main()
