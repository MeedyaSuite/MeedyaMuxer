# Chapter pictures in MP3 (APIC in each CHAP frame), ID3v2.3 for them, and the long-name fault (CP3, D-127).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only; real FFmpeg; Apple's reader (read only) where swiftc exists. The Trash is a folder."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_apple
import chapter_files
import chapter_fixtures as fx
import chapter_pictures as pictures
import chapter_save
import chapter_saving as saving
import chapter_sound
import chapters
import media_fixtures as media

THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


def name(text, language='en'):
    return {'name': text, 'language': language}


def make_jpeg(folder, filename, colour):
    path = Path(folder) / filename
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', '-q:v', '3', str(path)], check=True)
    return path.read_bytes()


def probe_chapters(path):
    data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                     capture_output=True, text=True).stdout)
    return [c['tags'].get('title') for c in data['chapters']]


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class Mp3Pictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    def setUp(self):
        Mp3Pictures.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def mp3(self, filename='sound.mp3', version=4, chaptered=True, extra_tags=()):
        """A generated MP3 with the given ID3 version, optional chapters, and an artist, a date and a sort name (a
        version 2.4 only frame)."""
        path = self.folder / filename
        listing = self.folder / 'seed.ffmeta'
        listing.write_text(';FFMETADATA1\n' + (''.join(
            f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in THREE) if chaptered else ''))
        tags = ['-metadata', 'artist=Test Artist', '-metadata', 'date=2020-05-01', '-metadata', 'artist-sort=Artist, Test',
                *extra_tags]
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-i', listing,
                  '-map', '0:a', '-map_chapters', '1', '-c:a', 'libmp3lame', *tags, '-id3v2_version', str(version), path)
        return path

    def give(self, indexes=(0, 1, 2)):
        def change(document):
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                if position in indexes:
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file', f'p{position}.jpg')
        return change

    def version_of(self, path):
        return chapter_sound.read_tag(chapter_sound.tag_head(path))[0]

    def art_digests(self, path):
        found = chapter_sound.read_chapters(chapter_sound.tag_head(path))
        return [hashlib.sha256(item['picture']).hexdigest() if item['picture'] else None for item in found]

    # Pictures -----------------------------------------------------------------------------------------------
    def test_pictures_in_a_file_with_no_tag_are_written_as_version_2_3_and_read_by_ffmpeg_and_apple(self):
        path = self.folder / 'plain.mp3'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame',
                  '-id3v2_version', '0', '-write_id3v1', '0', path)
        self.saver.save(path, lambda d: d['editions'].append(chapters.new_edition(
            [chapters.new_chapter(s * 1_000_000, [name(t)]) for s, _, t in THREE], True)) or self.give()(d))
        self.assertEqual(self.version_of(path), 3)
        self.assertEqual(probe_chapters(path), ['Intro', 'Main', 'End'])
        self.assertEqual(self.art_digests(path), [hashlib.sha256(j).hexdigest() for j in self.jpegs])
        if chapter_apple.available():
            art = chapter_apple.artwork(path)
            locale = next(iter(art))
            self.assertEqual([digest for _, (digest, _) in art[locale]], [hashlib.sha256(j).hexdigest() for j in self.jpegs])
        document = self.saver.read(path)[0]
        self.assertEqual([c['picture']['origin'] for c in document['editions'][0]['chapters']], ['kept'] * 3)

    def test_a_version_2_3_file_keeps_version_2_3_and_pictures_can_be_added_replaced_and_removed(self):
        path = self.mp3('v3.mp3', version=3)
        self.assertEqual(self.version_of(path), 3)
        self.saver.save(path, self.give({0, 2}))
        self.assertEqual(self.version_of(path), 3)
        self.assertEqual([d is not None for d in self.art_digests(path)], [True, False, True])

        def replace(document):
            document['editions'][0]['chapters'][0]['picture'] = pictures.store(self.saver.pictures, self.jpegs[1], 'file')
            document['editions'][0]['chapters'][2].pop('picture')
        self.saver.save(path, replace)
        self.assertEqual(self.art_digests(path), [hashlib.sha256(self.jpegs[1]).hexdigest(), None, None])
        self.assertEqual(probe_chapters(path), ['Intro', 'Main', 'End'])

    def test_a_version_2_4_tag_becomes_2_3_with_exact_frames_converted_and_the_rest_listed(self):
        path = self.mp3('v4.mp3', version=4)
        before = chapter_sound.read_tag(chapter_sound.tag_head(path))[1]
        ids = {identifier for identifier, _ in before}
        self.assertIn('TDRC', ids)
        self.assertIn('TSOP', ids)   # a frame that exists only in version 2.4
        document = self.saver.read(path)[0]
        self.give()(document)
        rows = chapters.plain_chapters(document)
        plan = chapter_sound.tag_plan(path, [(c['start'], c['end'], 'x') for c in rows], [b'p'] * 3)
        self.assertEqual((plan['version'], plan['convert'], plan['lost']), (3, True, ['TSOP']))
        # The check lists the left-out frame before the save, as a loss item
        result = chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp3',
                                          'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)
        self.assertEqual([i['id'] for i in result['losses'] if i['kind'] == 'tag-frames'],
                         ['tag frame: TSOP has no version 2.3 form and is left out'])
        self.assertEqual(result['tagLost'], ['TSOP'])
        self.saver.save(path, self.give(), agreedTagLoss=result['tagLost'])
        self.assertEqual(self.version_of(path), 3)
        after = {identifier for identifier, _ in chapter_sound.read_tag(chapter_sound.tag_head(path))[1]}
        self.assertTrue({'TYER', 'TDAT', 'TPE1'} <= after)
        self.assertNotIn('TDRC', after)
        self.assertNotIn('TSOP', after)
        self.assertEqual(probe_chapters(path), ['Intro', 'Main', 'End'])
        self.assertEqual(len([d for d in self.art_digests(path) if d]), 3)

    def test_a_version_2_4_tag_whose_chapters_need_nothing_special_stays_2_4(self):
        path = self.mp3('stays.mp3', version=4)
        before = chapter_sound.mp3_inventory(path)['frames']
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Short')))
        self.assertEqual(self.version_of(path), 4)
        self.assertEqual(chapter_sound.mp3_inventory(path)['frames'], before)

    # The long-name fault --------------------------------------------------------------------------------------
    def test_a_300_byte_chapter_name_saves_and_reads_back_in_both_readers(self):
        # Fails on the code before D-127: a version 2.4 tag with a 128-byte sub-frame is read by no chapter reader, so
        # the save's own check refused it.
        path = self.mp3('long.mp3', version=4)
        long_name = 'Chapitres ' + 'é' * 145   # 300 bytes in UTF-8
        self.assertEqual(len(long_name.encode()), 300)
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][1]['names'].__setitem__(0, name(long_name)),
                        agreedTagLoss=['TSOP'])
        self.assertEqual(self.version_of(path), 3)
        self.assertEqual(probe_chapters(path), ['Intro', long_name, 'End'])
        if chapter_apple.available():
            art = chapter_apple.artwork(path)
            self.assertEqual([title for title, _ in art[next(iter(art))]], ['Intro', long_name, 'End'])
        self.assertEqual(self.saver.read(path)[0]['editions'][0]['chapters'][1]['names'][0]['name'], long_name)

    def test_a_version_2_4_file_with_big_chapter_frames_made_elsewhere_shows_its_chapters_and_pictures(self):
        # Built by hand: version 2.4 with a picture inside each CHAP frame, which FFmpeg cannot read.
        def frame(identifier, body):
            size = len(body)
            return identifier + bytes([(size >> 21) & 127, (size >> 14) & 127, (size >> 7) & 127, size & 127]) + b'\0\0' + body
        frames = b''
        ids = []
        for number, (start, end, title) in enumerate(THREE):
            element = b'chp%d' % number
            ids.append(element)
            subs = frame(b'TIT2', b'\x03' + title.encode() + b'\0') + frame(b'APIC', b'\x00image/jpeg\0\x00\0' + self.jpegs[number])
            frames += frame(b'CHAP', element + b'\0' + struct.pack('>IIII', start, end, 0xFFFFFFFF, 0xFFFFFFFF) + subs)
        tag = b'ID3\x04\x00\x00' + bytes([(len(frames) >> 21) & 127, (len(frames) >> 14) & 127, (len(frames) >> 7) & 127,
                                          len(frames) & 127]) + frames
        sound = self.folder / 'sound.mp3'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame',
                  '-id3v2_version', '0', '-write_id3v1', '0', sound)
        path = self.folder / 'elsewhere.mp3'
        path.write_bytes(tag + sound.read_bytes())
        # FFmpeg 9.0.x reads none of these version 2.4 chapter frames; 9.1 reads them (e828b52165, #362 group E). The
        # app reads them itself either way, which is what the lines below test.
        if (media.ffmpeg_version() or (9, 0)) < (9, 1):
            self.assertEqual(probe_chapters(path), [], 'FFmpeg reads none of it')
        else:
            self.assertIn(probe_chapters(path), ([], ['Intro', 'Main', 'End']))
        document = self.saver.read(path)[0]
        self.assertEqual([c['names'][0]['name'] for c in document['editions'][0]['chapters']], ['Intro', 'Main', 'End'])
        self.assertEqual([c['picture']['sha256'] for c in document['editions'][0]['chapters']],
                         [hashlib.sha256(j).hexdigest() for j in self.jpegs])
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Renamed')))
        self.assertEqual(self.version_of(path), 3)   # converted: the pictures stay and readers can find them
        self.assertEqual(probe_chapters(path), ['Renamed', 'Main', 'End'])
        self.assertEqual(self.art_digests(path), [hashlib.sha256(j).hexdigest() for j in self.jpegs])

    def test_text_encodings_of_names_are_read(self):
        def frame(identifier, body):
            return identifier + struct.pack('>I', len(body)) + b'\0\0' + body
        names = {0: 'Plain'.encode('latin-1'), 1: b'\xff\xfe' + 'Ünï'.encode('utf-16-le'), 2: 'Ünï'.encode('utf-16-be'),
                 3: 'Ünï'.encode('utf-8')}
        for encoding, data in names.items():
            with self.subTest(encoding=encoding):
                body = bytes([encoding]) + data + (b'\0\0' if encoding in (1, 2) else b'\0')
                self.assertEqual(chapter_sound._decode_text(body), 'Plain' if encoding == 0 else 'Ünï')

    # Stopping ------------------------------------------------------------------------------------------------
    def test_the_original_is_unchanged_when_the_copy_fails_its_checks(self):
        from unittest.mock import patch
        path = self.mp3('stop.mp3', version=4)
        before = saving.sha(path)
        for module, attribute in ((chapter_save, 'verify_mp3_pictures'), (chapter_sound, 'write_mp3')):
            with self.subTest(stage=attribute):
                with patch.object(module, attribute, side_effect=ValueError('Stopped at your request.')):
                    with self.assertRaises(ValueError):
                        self.saver.save(path, self.give())
                self.assertEqual(saving.sha(path), before)
                self.assertEqual(self.saver.leftovers(path), [])


if __name__ == '__main__':
    unittest.main()
