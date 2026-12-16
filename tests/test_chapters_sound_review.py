# MP3 chapter pictures and links follow their chapter, and a file with no tag can get chapters (review of f06bdbe).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: a regression test for the MP3 chapter writer in src/engine/chapter_sound.py. An MP3 chapter is an ID3v2
# CHAP frame that can hold sub-frames such as a picture (APIC) and a link (WXXX). When chapters are edited the writer must
# hand each chapter its own picture and link, and must also cope with an MP3 that has no ID3 tag yet. It uses the Saver
# helper in tests/chapter_saving.py and the ID3 builders in tests/test_chapters_sound_tags.py.
"""Generated files only. Two faults: (1) a chapter's picture (APIC) and link (WXXX) were carried only to a new chapter that
started at exactly the same millisecond, so deleting 'One' and moving 'Two' to 0:00 gave Two One's picture, and moving a
chapter dropped its picture with no word. (2) An MP3 with no ID3 tag could never get chapters: the check that the copy
equals the original saw tag version None against 4 and refused every time."""
# hashlib fingerprints sound data so tests can prove it did not change.
import hashlib
# Path builds file paths.
from pathlib import Path
# struct packs and unpacks the big-endian numbers in CHAP frames.
import struct
# sys gives the import path.
import sys
# tempfile makes throwaway folders.
import tempfile
# unittest is the test framework.
import unittest

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Shared fixtures: tool paths, HAVE_MKV flag, run helper.
import chapter_fixtures as fx
# The Saver test double that calls the worker's save step.
import chapter_saving as saving
# The MP3 chapter frame writer under test.
import chapter_sound
# The chapter model and loss reporting.
import chapters
# Detects FFmpeg.
import media_fixtures as media
# ID3 builders reused from the sibling test: frame(), frames_of() and tag().
from test_chapters_sound_tags import frame, frames_of, tag

# APIC body (picture frame): text encoding 0, MIME type, picture type 3 (front cover), description, then fake image bytes
# that are easy to search for. One for chapter "One", one for chapter "Two".
PICTURE_ONE = b'\x00image/jpeg\0\x03cover\0' + b'ONE-PICTURE' * 5
# Same layout, different marker bytes for chapter "Two".
PICTURE_TWO = b'\x00image/jpeg\0\x03cover\0' + b'TWO-PICTURE' * 5
# WXXX body (user link frame): encoding 0, description "link", then the URL; only chapter "One" has one.
LINK_ONE = b'\x00link\0http://example.org/one'


# Protects the rule that a chapter's own picture and link travel with that chapter through deletes, moves and copies,
# and are never given to a different chapter. A failure means a person's artwork ends up on the wrong chapter or is lost.
# Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class PartsFollowTheirChapter(unittest.TestCase):
    # Once per class: a temp root and 4 seconds of tagless MP3 sound that every test reuses.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        holder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(holder.cleanup)
        # Keep its path.
        cls.root = Path(holder.name)
        # Counter that gives each test its own sub folder.
        cls.number = 0
        # Where the shared sound lives.
        cls.raw = cls.root / 'raw.mp3'
        # Make 4 seconds of sine wave as MP3 with no ID3 tags (the tests add their own tag).
        fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame', '-write_id3v2', '0',
               '-write_id3v1', '0', cls.raw)

    # Before each test: a fresh numbered folder and a Saver in it.
    def setUp(self):
        # Next case number (stored on the class so it keeps counting).
        PartsFollowTheirChapter.number += 1
        # This test's own folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The save helper.
        self.saver = saving.Saver(self.folder)

    # Helper (not a test): write song.mp3 with a title and two chapters: One (0-2 s, picture and link) and Two (2-4 s,
    # picture only). Output: the path.
    def two_chapters(self):
        # Build one CHAP frame. Body = element id, NUL, start/end ms and two "no offset" markers, then a title sub-frame
        # and any extra sub-frames.
        def chap(name, start, end, title, *parts):
            # Frame around the body described above.
            return frame('CHAP', name + b'\0' + struct.pack('>IIII', start, end, 0xFFFFFFFF, 0xFFFFFFFF)
                         + frame('TIT2', b'\x00' + title) + b''.join(parts))
        # Song title frame and the two chapters.
        frames = [frame('TIT2', b'\x03Song\0'),
                  chap(b'chp0', 0, 2000, b'One', frame('APIC', PICTURE_ONE), frame('WXXX', LINK_ONE)),
                  chap(b'chp1', 2000, 4000, b'Two', frame('APIC', PICTURE_TWO))]
        # The final file name.
        path = self.folder / 'song.mp3'
        # Tag then sound.
        path.write_bytes(tag(frames) + self.raw.read_bytes())
        # Give the path to the test.
        return path

    # Helper (not a test): the raw bytes of every CHAP frame of a file, in file order.
    def chaps(self, path):
        # Result list.
        out = []
        # frames_of()[1] is the list of (identifier, raw frame).
        for identifier, raw in frames_of(path)[1]:
            # Keep chapter frames only.
            if identifier == 'CHAP':
                # Append the whole raw frame.
                out.append(raw)
        # All chapter frames.
        return out

    # Scenario: read the sample back. A failure means the reader does not report which sub-frames each chapter holds,
    # or gives two chapters the same element id (the key that later matches pictures to chapters).
    def test_a_chapter_reads_with_the_parts_its_frame_holds(self):
        # Make the sample.
        path = self.two_chapters()
        # Read it through the app's reader.
        document = self.saver.read(path)[0]
        # Unpack the two chapters.
        first, second = document['editions'][0]['chapters']
        # One holds a picture and a link.
        self.assertEqual(first['id3'], ['APIC', 'WXXX'])
        # Two holds a picture only.
        self.assertEqual(second['id3'], ['APIC'])
        # Their ids must differ.
        self.assertNotEqual(first['id3Element'], second['id3Element'])

    # Scenario: delete One, then move Two to 0:00 (the old time of One). A failure means Two got One's picture or
    # link because they started at the same millisecond (the original fault 1).
    def test_deleting_one_and_moving_two_to_the_start_keeps_twos_own_picture_and_not_ones(self):
        # Make the sample.
        path = self.two_chapters()

        # The edit: remove the first chapter and move the remaining one to the start.
        def change(document):
            # Chapters of the first edition.
            rows = document['editions'][0]['chapters']
            # Delete One.
            del rows[0]
            # Move Two to 0.
            rows[0]['start'] = 0
        # Save through the worker.
        self.saver.save(path, change)
        # Chapter frames after the save.
        raws = self.chaps(path)
        # Only one chapter remains.
        self.assertEqual(len(raws), 1)
        # It holds Two's own picture.
        self.assertIn(b'TWO-PICTURE', raws[0])
        # It must not hold One's picture.
        self.assertNotIn(b'ONE-PICTURE', raws[0])
        # Nor One's link.
        self.assertNotIn(b'example.org/one', raws[0])

    # Scenario: move chapter One to 1.0-1.9 s. A failure means its picture or link was dropped silently, or leaked
    # to Two.
    def test_moving_a_chapter_keeps_its_picture_and_link(self):
        # Make the sample.
        path = self.two_chapters()

        # The edit: new start and end for the first chapter.
        def change(document):
            # New start in nanoseconds.
            document['editions'][0]['chapters'][0]['start'] = 1_000_000_000
            # New end in nanoseconds.
            document['editions'][0]['chapters'][0]['end'] = 1_900_000_000
        # Save through the worker.
        self.saver.save(path, change)
        # Map chapter title to its raw frame.
        by_title = {}
        # Look at each saved chapter frame.
        for raw in self.chaps(path):
            # Titles are stored as UTF-16 text in these frames, so search for the UTF-16 form of "One".
            title = b'One' if 'One'.encode('utf-16-le') in raw else b'Two'
            # Remember the frame under its title.
            by_title[title] = raw
        # One keeps its picture...
        self.assertIn(b'ONE-PICTURE', by_title[b'One'])
        # ...and its link.
        self.assertIn(b'example.org/one', by_title[b'One'])
        # Two keeps its picture.
        self.assertIn(b'TWO-PICTURE', by_title[b'Two'])
        # Two must not receive One's picture.
        self.assertNotIn(b'ONE-PICTURE', by_title[b'Two'])

    # Scenario: add a duplicate of One (new uid, later time). A failure means the check did not warn that a copy
    # cannot carry the picture, or the picture was duplicated onto the copy.
    def test_a_copy_of_a_chapter_does_not_get_the_picture_and_the_checks_say_so(self):
        # Make the sample.
        path = self.two_chapters()
        # Read it.
        document = self.saver.read(path)[0]
        # Shallow copy of the first chapter (keeps its id3Element).
        copy = dict(document['editions'][0]['chapters'][0])
        # Give it a new uid and a new time slot at 3.0-3.5 s.
        copy.update(uid=999, start=3_000_000_000, end=3_500_000_000)
        # Add it to the document.
        document['editions'][0]['chapters'].append(copy)
        # Ask which things an MP3 save would lose.
        phrases, _ = chapters.losses_for(document, 'mp3')
        # One phrase must say pictures are lost for a copy.
        self.assertTrue(any(p.startswith('chapter pictures:') and 'copy' in p for p in phrases), phrases)

        # The edit for the real save: append the same copy.
        def change(doc):
            # Add the copy.
            doc['editions'][0]['chapters'].append(copy)
        # Save through the worker.
        self.saver.save(path, change)
        # Chapter frames after the save.
        raws = self.chaps(path)
        # Exactly one frame (the original) carries One's picture.
        self.assertEqual(sum(b'ONE-PICTURE' in raw for raw in raws), 1)

    # Scenario: a brand new chapter without an id placed at the time of the deleted One. A failure means the new
    # chapter inherits One's picture or link by time match, or Two lost its own.
    def test_a_new_chapter_with_no_id_at_the_deleted_ones_time_gets_no_picture_or_link(self):
        # The app sends no id for a chapter it creates, but ids for those read from the file.
        path = self.two_chapters()
        # Read it so Two's id can be checked at the end.
        document = self.saver.read(path)[0]
        # Chapter Two as read.
        second = document['editions'][0]['chapters'][1]

        # The edit: replace One with a new chapter at 0 s, no id3Element key.
        def change(doc):
            # Chapters of the first edition.
            rows = doc['editions'][0]['chapters']
            # Delete One.
            del rows[0]
            # Insert the brand new chapter at the front.
            rows.insert(0, {'uid': 777, 'start': 0, 'end': 1_000_000_000, 'names': [{'name': 'New', 'language': 'en'}],
                            'hidden': False, 'enabled': True})
        # Save through the worker.
        self.saver.save(path, change)
        # Map chapter title to raw frame.
        by_title = {}
        # Look at each saved chapter frame.
        for raw in self.chaps(path):
            # Decide by title text (UTF-16 or plain bytes) which chapter this is.
            by_title[b'New' if 'New'.encode('utf-16-le') in raw or b'New' in raw else b'Two'] = raw
        # The new chapter has no picture of One's.
        self.assertNotIn(b'ONE-PICTURE', by_title[b'New'])
        # And no link of One's.
        self.assertNotIn(b'example.org/one', by_title[b'New'])
        # Two kept its own picture.
        self.assertIn(b'TWO-PICTURE', by_title[b'Two'])
        # Precondition check: the reader did give Two an id (a non-empty value).
        self.assertTrue(second['id3Element'])

    # Scenario: a copy of Two whose id was dropped (as the app does) and which starts earlier. A failure means the
    # copy, being first in time, took the picture away from the original Two.
    def test_a_copy_moved_earlier_without_its_id_does_not_steal_the_originals_picture(self):
        # Make the sample.
        path = self.two_chapters()

        # The edit: insert an id-less copy of Two at the front.
        def change(doc):
            # Chapters of the first edition.
            rows = doc['editions'][0]['chapters']
            # Copy of the second chapter.
            copy = dict(rows[1])
            copy.pop('id3Element', None)   # what the app's copy does
            # New uid and an earlier time (0.5-0.9 s).
            copy.update(uid=999, start=500_000_000, end=900_000_000)
            # Put it first.
            rows.insert(0, copy)
        # Save through the worker.
        self.saver.save(path, change)
        # Chapter frames after the save.
        raws = self.chaps(path)
        # Only one frame holds Two's picture.
        self.assertEqual(sum(b'TWO-PICTURE' in raw for raw in raws), 1)
        # Start times (ms) of each frame: skip the element id and NUL, plus the 10 byte frame header, then read 4 bytes.
        starts = [struct.unpack('>I', raw[raw.find(b'\0') + 1 + 10:][:4])[0] for raw in raws]
        # The frame that kept the picture.
        owner = next(raw for raw in raws if b'TWO-PICTURE' in raw)
        # Its start must still be 2000 ms (the original Two); starts is only the failure message.
        self.assertEqual(struct.unpack('>I', owner[owner.find(b'\0', 10) + 1:][:4])[0], 2000, starts)

    # Scenario: the same id-less copy, but only the check is run. A failure means the warning is missing or names the
    # wrong chapter, so the person would not know the copy has no picture.
    def test_a_copy_without_its_id_is_named_by_the_checks_as_losing_the_picture(self):
        # Read the sample.
        document = self.saver.read(self.two_chapters())[0]
        # The chapter list.
        rows = document['editions'][0]['chapters']
        # Copy of chapter One.
        copy = dict(rows[0])
        # Drop its id, as the app's copy does (KeyError if the reader did not set one).
        copy.pop('id3Element')
        # Give it a recognisable name.
        copy['names'] = [{'name': 'Copy of One', 'language': 'en'}]
        # Put it first.
        rows.insert(0, copy)
        # Ask what an MP3 save would lose.
        phrases, _ = chapters.losses_for(document, 'mp3')
        # Exactly one picture warning.
        self.assertEqual(len([p for p in phrases if p.startswith('chapter pictures:')]), 1, phrases)
        # It names the copy.
        self.assertIn('Copy of One', phrases[0])

    # Scenario: call the frame builder directly with rows that carry no ids. A failure means the older behaviour
    # (match by identical start millisecond) was lost for callers that do not track ids.
    def test_rows_with_no_ids_at_all_still_match_by_the_same_millisecond(self):
        # A caller that does not track ids keeps the old behaviour.
        path = self.two_chapters()
        # The frames of the original tag.
        raw_frames = frames_of(path)[1]
        # (start ns, end ns, title) rows at the same times as the original chapters.
        rows = [(0, 2_000_000_000, 'One'), (2_000_000_000, 4_000_000_000, 'Two')]
        # Build the new chapter frames for ID3 version 4.
        made, _ = chapter_sound.chapter_frames(rows, raw_frames, 4)
        # Each new frame carries the picture of the old frame with the same start.
        self.assertTrue(b'ONE-PICTURE' in made[0] and b'TWO-PICTURE' in made[1])

    # Scenario: ask what would be lost saving to MKV, MP4 and FLAC versus MP3. A failure means the person is not told
    # pictures and links are dropped in formats that cannot hold them, or is wrongly told for MP3.
    def test_pictures_and_links_are_listed_as_left_out_when_the_output_is_not_mp3(self):
        # Read the sample.
        document = self.saver.read(self.two_chapters())[0]
        # The three output formats that cannot keep ID3 pictures.
        for output in ('mkv', 'mp4', 'flac'):
            # Loss phrases for that output.
            phrases, _ = chapters.losses_for(document, output)
            # One must name chapter pictures and the count of 2 chapters.
            self.assertTrue(any(p.startswith('chapter pictures:') and '2 chapter' in p for p in phrases), (output, phrases))
        # For MP3 no such phrase may appear.
        self.assertFalse(any(p.startswith('chapter pictures:') for p in chapters.losses_for(document, 'mp3')[0]))

    # Scenario: convert the loss phrase to a structured loss item. A failure means the app would show it as a
    # generic loss rather than the 'chapter-parts' kind it has special wording for.
    def test_the_loss_phrase_becomes_a_loss_item_of_its_own_kind(self):
        # Imported here because only this test uses it.
        import loss_items
        # Turn the phrase into loss items for an MKV container.
        items = loss_items.items_from_phrases(['chapter pictures: the pictures and links of 2 chapter(s) left out'],
                                              container='MKV')
        # The first item must be of the chapter-parts kind.
        self.assertEqual(items[0]['kind'], 'chapter-parts')


# Protects saving chapters into an MP3 that has no ID3 tag at all (fault 2). A failure means such files can never get
# chapters. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class FirstTag(unittest.TestCase):
    # Scenario: a bare MP3 gets two chapters. A failure means the save is refused, the sound changed, the tag is not
    # ID3v2.4, the chapters cannot be read back, or temp files are left.
    def test_an_mp3_with_no_tag_gets_chapters_and_its_sound_is_unchanged(self):
        # Throwaway folder.
        with tempfile.TemporaryDirectory() as holder:
            # Path form.
            folder = Path(holder)
            # The sample file.
            path = folder / 'bare.mp3'
            # Make 4 seconds of MP3 asking FFmpeg not to write ID3v2 or ID3v1 tags.
            fx.run('ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=4', '-c:a', 'libmp3lame', '-write_id3v2', '0',
                   '-write_id3v1', '0', path)
            # Read the file.
            data = path.read_bytes()
            if data[:3] == b'ID3':   # take off any tag the encoder wrote, by hand, so that the file has none
                # Tag size from four 7-bit bytes.
                size = (data[6] & 127) << 21 | (data[7] & 127) << 14 | (data[8] & 127) << 7 | (data[9] & 127)
                # Keep only what follows the tag.
                data = data[10 + size:]
                # Write the stripped file back.
                path.write_bytes(data)
            # Precondition: no tag.
            self.assertNotEqual(data[:3], b'ID3')
            # Fingerprint of the sound.
            sound = hashlib.sha256(data).hexdigest()
            # The save helper.
            saver = saving.Saver(folder)

            # The edit: add an edition with two chapters.
            def change(document):
                # Append a default edition with chapters Start (0 s) and Middle (2 s).
                document['editions'].append(chapters.new_edition(
                    [chapters.new_chapter(0, [{'name': 'Start', 'language': 'und'}]),
                     chapters.new_chapter(2_000_000_000, [{'name': 'Middle', 'language': 'und'}])], True))
            # Save through the worker.
            saver.save(path, change)
            # Parse the new tag.
            version, frames, rest = frames_of(path)
            # A new tag is written as ID3v2.4.
            self.assertEqual(version, 4)
            # The sound is unchanged.
            self.assertEqual(hashlib.sha256(rest).hexdigest(), sound)
            # Read the chapter names back.
            names = [c['names'][0]['name'] for c in saver.read(path)[0]['editions'][0]['chapters']]
            # Both chapters are there, in order.
            self.assertEqual(names, ['Start', 'Middle'])
            # No temporary files left behind.
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.meedya-chapters-')], [])

    # Scenario: the safety comparison fed with six before/after summaries. A failure means the guard no longer refuses
    # a changed sound, an extra frame or an unexpected version, or no longer accepts the tag-less case.
    def test_the_comparison_still_refuses_a_changed_sound_or_an_extra_frame(self):
        # Summary of a file with no tag: version None, no frames, sound fingerprint 'a'.
        none = {'version': None, 'frames': [], 'rest': 'a'}
        # A new v2.4 tag with no other frames and the same sound is fine.
        self.assertTrue(chapter_sound.same_apart_from_chapters(none, {'version': 4, 'frames': [], 'rest': 'a'}))
        # A different sound is refused.
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 4, 'frames': [], 'rest': 'b'}))
        # An extra non-chapter frame is refused.
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 4, 'frames': [b'x'], 'rest': 'a'}))
        self.assertTrue(chapter_sound.same_apart_from_chapters(none, {'version': 3, 'frames': [], 'rest': 'a'}))   # D-127
        # Version 3 with an extra frame is refused.
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 3, 'frames': [b'x'], 'rest': 'a'}))
        # Version 2 is not an accepted result.
        self.assertFalse(chapter_sound.same_apart_from_chapters(none, {'version': 2, 'frames': [], 'rest': 'a'}))
        # A real tag may not change its version from 3 to 4.
        self.assertFalse(chapter_sound.same_apart_from_chapters({'version': 3, 'frames': [], 'rest': 'a'},
                                                                {'version': 4, 'frames': [], 'rest': 'a'}))


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
