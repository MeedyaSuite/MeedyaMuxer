# MP3 chapter pictures and links follow their chapter, and a file with no tag can get chapters (review of f06bdbe).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. Two faults: (1) a chapter's picture (APIC) and link (WXXX) were carried only to a new chapter that
started at exactly the same millisecond, so deleting 'One' and moving 'Two' to 0:00 gave Two One's picture, and moving a
chapter dropped its picture with no word. (2) An MP3 with no ID3 tag could never get chapters: the check that the copy
equals the original saw tag version None against 4 and refused every time."""
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_fixtures as fx
import chapter_saving as saving
import chapter_sound
import chapters
import media_fixtures as media
from test_chapters_sound_tags import frame, frames_of, tag

PICTURE_ONE = b'\x00image/jpeg\0\x03cover\0' + b'ONE-PICTURE' * 5
PICTURE_TWO = b'\x00image/jpeg\0\x03cover\0' + b'TWO-PICTURE' * 5
LINK_ONE = b'\x00link\0http://example.org/one'


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class PartsFollowTheirChapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        cls.number = 0
        cls.raw = cls.root / 'raw.mp3'
        fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame', '-write_id3v2', '0',
               '-write_id3v1', '0', cls.raw)

    def setUp(self):
        PartsFollowTheirChapter.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def two_chapters(self):
        def chap(name, start, end, title, *parts):
            return frame('CHAP', name + b'\0' + struct.pack('>IIII', start, end, 0xFFFFFFFF, 0xFFFFFFFF)
                         + frame('TIT2', b'\x00' + title) + b''.join(parts))
        frames = [frame('TIT2', b'\x03Song\0'),
                  chap(b'chp0', 0, 2000, b'One', frame('APIC', PICTURE_ONE), frame('WXXX', LINK_ONE)),
                  chap(b'chp1', 2000, 4000, b'Two', frame('APIC', PICTURE_TWO))]
        path = self.folder / 'song.mp3'
        path.write_bytes(tag(frames) + self.raw.read_bytes())
        return path

    def chaps(self, path):
        out = []
        for identifier, raw in frames_of(path)[1]:
            if identifier == 'CHAP':
                out.append(raw)
        return out

    def test_a_chapter_reads_with_the_parts_its_frame_holds(self):
        path = self.two_chapters()
        document = self.saver.read(path)[0]
        first, second = document['editions'][0]['chapters']
        self.assertEqual(first['id3'], ['APIC', 'WXXX'])
        self.assertEqual(second['id3'], ['APIC'])
        self.assertNotEqual(first['id3Element'], second['id3Element'])

    def test_deleting_one_and_moving_two_to_the_start_keeps_twos_own_picture_and_not_ones(self):
        path = self.two_chapters()

        def change(document):
            rows = document['editions'][0]['chapters']
            del rows[0]
            rows[0]['start'] = 0
        self.saver.save(path, change)
        raws = self.chaps(path)
        self.assertEqual(len(raws), 1)
        self.assertIn(b'TWO-PICTURE', raws[0])
        self.assertNotIn(b'ONE-PICTURE', raws[0])
        self.assertNotIn(b'example.org/one', raws[0])

    def test_moving_a_chapter_keeps_its_picture_and_link(self):
        path = self.two_chapters()

        def change(document):
            document['editions'][0]['chapters'][0]['start'] = 1_000_000_000
            document['editions'][0]['chapters'][0]['end'] = 1_900_000_000
        self.saver.save(path, change)
        by_title = {}
        for raw in self.chaps(path):
            title = b'One' if 'One'.encode('utf-16-le') in raw else b'Two'
            by_title[title] = raw
        self.assertIn(b'ONE-PICTURE', by_title[b'One'])
        self.assertIn(b'example.org/one', by_title[b'One'])
        self.assertIn(b'TWO-PICTURE', by_title[b'Two'])
        self.assertNotIn(b'ONE-PICTURE', by_title[b'Two'])

    def test_a_copy_of_a_chapter_does_not_get_the_picture_and_the_checks_say_so(self):
        path = self.two_chapters()
        document = self.saver.read(path)[0]
        copy = dict(document['editions'][0]['chapters'][0])
        copy.update(uid=999, start=3_000_000_000, end=3_500_000_000)
        document['editions'][0]['chapters'].append(copy)
        phrases, _ = chapters.losses_for(document, 'mp3')
        self.assertTrue(any(p.startswith('chapter pictures:') and 'copy' in p for p in phrases), phrases)

        def change(doc):
            doc['editions'][0]['chapters'].append(copy)
        self.saver.save(path, change)
        raws = self.chaps(path)
        self.assertEqual(sum(b'ONE-PICTURE' in raw for raw in raws), 1)

    def test_a_new_chapter_with_no_id_at_the_deleted_ones_time_gets_no_picture_or_link(self):
        # The app sends no id for a chapter it creates, but ids for those read from the file.
        path = self.two_chapters()
        document = self.saver.read(path)[0]
        second = document['editions'][0]['chapters'][1]

        def change(doc):
            rows = doc['editions'][0]['chapters']
            del rows[0]
            rows.insert(0, {'uid': 777, 'start': 0, 'end': 1_000_000_000, 'names': [{'name': 'New', 'language': 'en'}],
                            'hidden': False, 'enabled': True})
        self.saver.save(path, change)
        by_title = {}
        for raw in self.chaps(path):
            by_title[b'New' if 'New'.encode('utf-16-le') in raw or b'New' in raw else b'Two'] = raw
        self.assertNotIn(b'ONE-PICTURE', by_title[b'New'])
        self.assertNotIn(b'example.org/one', by_title[b'New'])
        self.assertIn(b'TWO-PICTURE', by_title[b'Two'])
        self.assertTrue(second['id3Element'])

    def test_a_copy_moved_earlier_without_its_id_does_not_steal_the_originals_picture(self):
        path = self.two_chapters()

        def change(doc):
            rows = doc['editions'][0]['chapters']
            copy = dict(rows[1])
            copy.pop('id3Element', None)   # what the app's copy does
            copy.update(uid=999, start=500_000_000, end=900_000_000)
            rows.insert(0, copy)
        self.saver.save(path, change)
        raws = self.chaps(path)
        self.assertEqual(sum(b'TWO-PICTURE' in raw for raw in raws), 1)
        starts = [struct.unpack('>I', raw[raw.find(b'\0') + 1 + 10:][:4])[0] for raw in raws]
        owner = next(raw for raw in raws if b'TWO-PICTURE' in raw)
        self.assertEqual(struct.unpack('>I', owner[owner.find(b'\0', 10) + 1:][:4])[0], 2000, starts)

    def test_a_copy_without_its_id_is_named_by_the_checks_as_losing_the_picture(self):
        document = self.saver.read(self.two_chapters())[0]
        rows = document['editions'][0]['chapters']
        copy = dict(rows[0])
        copy.pop('id3Element')
        copy['names'] = [{'name': 'Copy of One', 'language': 'en'}]
        rows.insert(0, copy)
        phrases, _ = chapters.losses_for(document, 'mp3')
        self.assertEqual(len([p for p in phrases if p.startswith('chapter pictures:')]), 1, phrases)
        self.assertIn('Copy of One', phrases[0])

    def test_rows_with_no_ids_at_all_still_match_by_the_same_millisecond(self):
        # A caller that does not track ids keeps the old behaviour.
        path = self.two_chapters()
        raw_frames = frames_of(path)[1]
        rows = [(0, 2_000_000_000, 'One'), (2_000_000_000, 4_000_000_000, 'Two')]
        made, _ = chapter_sound.chapter_frames(rows, raw_frames, 4)
        self.assertTrue(b'ONE-PICTURE' in made[0] and b'TWO-PICTURE' in made[1])

    def test_pictures_and_links_are_listed_as_left_out_when_the_output_is_not_mp3(self):
        document = self.saver.read(self.two_chapters())[0]
        for output in ('mkv', 'mp4', 'flac'):
            phrases, _ = chapters.losses_for(document, output)
            self.assertTrue(any(p.startswith('chapter pictures:') and '2 chapter' in p for p in phrases), (output, phrases))
        self.assertFalse(any(p.startswith('chapter pictures:') for p in chapters.losses_for(document, 'mp3')[0]))

    def test_the_loss_phrase_becomes_a_loss_item_of_its_own_kind(self):
        import loss_items
        items = loss_items.items_from_phrases(['chapter pictures: the pictures and links of 2 chapter(s) left out'],
                                              container='MKV')
        self.assertEqual(items[0]['kind'], 'chapter-parts')


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class FirstTag(unittest.TestCase):
    def test_an_mp3_with_no_tag_gets_chapters_and_its_sound_is_unchanged(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder)
            path = folder / 'bare.mp3'
            fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame', '-write_id3v2', '0',
                   '-write_id3v1', '0', path)
            data = path.read_bytes()
            if data[:3] == b'ID3':   # take off any tag the encoder wrote, by hand, so that the file has none
                size = (data[6] & 127) << 21 | (data[7] & 127) << 14 | (data[8] & 127) << 7 | (data[9] & 127)
                data = data[10 + size:]
                path.write_bytes(data)
            self.assertNotEqual(data[:3], b'ID3')
            sound = hashlib.sha256(data).hexdigest()
            saver = saving.Saver(folder)

            def change(document):
                document['editions'].append(chapters.new_edition(
                    [chapters.new_chapter(0, [{'name': 'Start', 'language': 'und'}]),
                     chapters.new_chapter(2_000_000_000, [{'name': 'Middle', 'language': 'und'}])], True))
            saver.save(path, change)
            version, frames, rest = frames_of(path)
            self.assertEqual(version, 4)
            self.assertEqual(hashlib.sha256(rest).hexdigest(), sound)
            names = [c['names'][0]['name'] for c in saver.read(path)[0]['editions'][0]['chapters']]
            self.assertEqual(names, ['Start', 'Middle'])
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.meedya-chapters-')], [])

    def test_the_comparison_still_refuses_a_changed_sound_or_an_extra_frame(self):
        none = {'version': None, 'frames': [], 'rest': 'a'}
        self.assertTrue(chapter_sound.same_apart_from_chapters(none, {'version': 4, 'frames': [], 'rest': 'a'}))
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 4, 'frames': [], 'rest': 'b'}))
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 4, 'frames': [b'x'], 'rest': 'a'}))
        self.assertTrue(chapter_sound.same_apart_from_chapters(none, {'version': 3, 'frames': [], 'rest': 'a'}))   # D-127
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 3, 'frames': [b'x'], 'rest': 'a'}))
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 2, 'frames': [], 'rest': 'a'}))
        self.assertFalse(chapter_sound.same_apart_from_chapters({'version': 3, 'frames': [], 'rest': 'a'},
                                                                {'version': 4, 'frames': [], 'rest': 'a'}))


if __name__ == '__main__':
    unittest.main()
