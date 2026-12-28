# Tests that a MOV whose uncompressed (PCM) sound has been trimmed is saved the build 111 way: index in front, data in its old order (D-605).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the time-ordered rewrite (D-594) re-groups PCM sound into other chunks. FFmpeg applies an edit list by dropping whole
# PCM packets outside it and cutting packets by chunk, so for a TRIMMED track (an edit list starting or ending part-way through the
# sound) the bytes it shows no longer match the original's and a chapter save, title edit or metadata save was refused with "The
# pictures or sound of the copy differ from the original". Such files are now not re-ordered; they only get the index moved to the front.
"""Trimmed PCM MOV: saves succeed, bytes unchanged, index in front, old order kept and said; untrimmed and delayed files are re-ordered."""
# io swallows the worker's printed output.
import io
# os sets the web-optimised setting.
import os
# shutil copies files and removes the working folder.
import shutil
# struct patches an edit list.
import struct
# sys sets the import path.
import sys
# tempfile makes the private working folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch changes the environment or a function for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
# The code under test and the fixtures (late imports are intended).
import chapter_mp4  # noqa: E402
import chapter_saving as saving  # noqa: E402
import chapters  # noqa: E402
import library_metadata as library  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import mp4_layout_probe as probe  # noqa: E402
import remux_helper as worker  # noqa: E402

# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# Cut the end off the sound's edit list of a MOV in place: the last 'elst' box is the sound's, and its first entry's length (in
# movie ticks, version 0, 4 bytes) is halved. Input: the file path. Does not touch any sample.
def trim_sound_end(path):
    """Make the sound track's edit list end half way through the sound."""
    # The whole file's bytes.
    data = bytearray(Path(path).read_bytes())
    # The last edit list box.
    at = data.rindex(b'elst')
    # Version 0 only (what FFmpeg writes here).
    assert data[at + 4] == 0
    # The first entry's length: after type (4), version and flags (4), count (4).
    place = at + 12
    # Halve it.
    data[place:place + 4] = struct.pack('>I', struct.unpack_from('>I', data, place)[0] // 2)
    # Write it back.
    Path(path).write_bytes(bytes(data))


# Trimmed PCM files through the three saving paths.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class TrimmedPcmTests(unittest.TestCase):
    # One private working folder, and the source clips, for the class.
    @classmethod
    def setUpClass(cls):
        # The folder.
        cls.root = Path(tempfile.mkdtemp(prefix='trimpcm-'))
        # A counter for the case folders.
        cls.count = 0
        # The untrimmed 60 s clip: H.264 with 16-bit PCM, about 11 MB, index at the end.
        cls.plain = cls.root / 'plain.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=60', '-f', 'lavfi',
                  '-i', 'anoisesrc=d=60:r=48000:seed=7', '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'pcm_s16le',
                  '-strict', '-2', cls.plain)
        # Start trimmed: a stream copy that starts at 7.3 s (an edit list starting part-way through the sound).
        cls.start = cls.root / 'start.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', '7.3', '-i', cls.plain, '-c', 'copy', cls.start)
        # End trimmed: the sound's edit list is cut to half the sound.
        cls.end = cls.root / 'end.mov'
        shutil.copyfile(cls.plain, cls.end)
        trim_sound_end(cls.end)
        # A whole-sound delay: an empty edit and then the whole sound.
        cls.delay = cls.root / 'delay.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-itsoffset', '0.517', '-i', cls.plain, '-i', cls.plain, '-map', '1:v',
                  '-map', '0:a', '-c', 'copy', cls.delay)
        # Two chapters in each, so the saver has a chapter list to add to (the untrimmed one gets them too).
        for clip in (cls.plain, cls.start, cls.end, cls.delay):
            chapter_mp4.write_chapters(clip, [(i * 10 ** 9, (i + 1) * 10 ** 9, {'en': f'C{i}'}) for i in range(2)], ['en'])

    # Remove the working folder.
    @classmethod
    def tearDownClass(cls):
        # Delete everything made here.
        shutil.rmtree(cls.root, ignore_errors=True)

    # A fresh copy of a source clip in a folder of its own. Input: the clip. Output: (folder, copy).
    def fresh(self, clip):
        # A folder of its own.
        type(self).count += 1
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        # The copy.
        copy = folder / clip.name
        shutil.copyfile(clip, copy)
        # Both.
        return folder, copy

    # The picture and sound bytes of a file as stored, ignoring edit lists: (picture, sound).
    def stored(self, path):
        # The shared helper per track.
        return mp4_edits._track_bytes(media.FFMPEG, path, 0), mp4_edits._track_bytes(media.FFMPEG, path, 1)

    # Save one more chapter with the setting on. Input: the clip. Output: (folder, saved file, Run Log lines, stored bytes before).
    def save_chapter(self, clip):
        # The copy and what is stored before.
        folder, path = self.fresh(clip)
        before = self.stored(path)

        # The edit: one more chapter.
        def add(document):
            # The chapter list.
            document['editions'][0]['chapters'].append(chapters.new_chapter(2000 * 1_000_000, [{'name': 'Added', 'language': 'en'}]))
        # The Run Log lines.
        lines = []
        # Save with the setting on.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress', lambda *a, **k: lines.append(str(a[-1]))):
            # This raised "The pictures or sound of the copy differ from the original" for a trimmed file.
            saving.Saver(folder).save(path, add)
        # Hand back.
        return folder, path, lines, before

    # Scenario: start and end trimmed files, chapter save.
    def test_chapter_save_of_a_trimmed_pcm_mov_succeeds_and_keeps_the_old_order(self):
        # Each trimmed clip.
        for clip in (self.start, self.end):
            with self.subTest(clip=clip.name):
                folder, path, lines, before = self.save_chapter(clip)
                # Same stored pictures and sound, three chapters, index in front.
                self.assertEqual(self.stored(path), before)
                self.assertEqual(len(saving.Saver(folder).read(path)[0]['editions'][0]['chapters']), 3)
                self.assertTrue(library.movie_layout(path)['fast_start'])
                # The reason is the stable sentence and the Run Log says the data stayed in its old order.
                self.assertEqual(mp4_edits.layout_refusal(path), mp4_edits.TRIMMED_PCM_REASON)
                self.assertTrue(any('old order' in line and 'trimmed' in line for line in lines), lines)

    # Scenario: start and end trimmed files, title edit and metadata save.
    def test_title_edit_and_metadata_save_of_a_trimmed_pcm_mov_succeed(self):
        # Each trimmed clip.
        for clip in (self.start, self.end):
            with self.subTest(clip=clip.name):
                # Title edit.
                folder, path = self.fresh(clip)
                before = self.stored(path)
                with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress'):
                    # This raised the same refusal for a trimmed file.
                    worker.edit_mp4_titles(path, worker.probe(path), worker.file_revision(path))
                self.assertEqual(self.stored(path), before)
                # Metadata save to a destination folder.
                folder, source = self.fresh(clip)
                movie = worker.probe(source)
                record = library.from_embedded(source, lambda _: movie)
                document = worker.metadata_editor_document(source, movie, record)
                state = worker.track_editor_state(source, movie, document['tracks'])
                (folder / 'saved').mkdir()
                with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'confirm_completion'), \
                        patch.object(worker, 'progress'), patch('sys.stdout', new_callable=io.StringIO):
                    worker.save_metadata_editor(source, record, document, {'revision': document['revision'], 'destination': str(folder / 'saved'),
                                                                           'fields': {'title': 'Edited'}, 'tracks': {}}, None, None, state)
                saved = list((folder / 'saved').glob(f'*/{source.name}'))
                self.assertEqual(len(saved), 1)
                self.assertEqual(self.stored(saved[0]), before)
                self.assertTrue(library.movie_layout(saved[0])['fast_start'])

    # Scenario: the untrimmed file and the whole-sound delay are still judged re-orderable (no refusal).
    def test_untrimmed_and_delayed_pcm_are_still_reordered(self):
        # The plain file and the one with a delay before the whole sound.
        for clip in (self.plain, self.delay):
            with self.subTest(clip=clip.name):
                # Not refused: the time-ordered writer is allowed to run.
                self.assertIsNone(mp4_edits.layout_refusal(clip))
                # And a chapter save still succeeds with the same stored bytes and the index in front.
                folder, path, lines, before = self.save_chapter(clip)
                self.assertEqual(self.stored(path), before)
                self.assertTrue(library.movie_layout(path)['fast_start'])
                self.assertFalse(any('trimmed' in line for line in lines), lines)

    # Scenario: the judgement itself, on the tables.
    def test_trimmed_judgement(self):
        # Each file's refusal reason.
        self.assertEqual(mp4_edits.layout_refusal(self.start), mp4_edits.TRIMMED_PCM_REASON)
        self.assertEqual(mp4_edits.layout_refusal(self.end), mp4_edits.TRIMMED_PCM_REASON)
        self.assertIsNone(mp4_edits.layout_refusal(self.plain))
        self.assertIsNone(mp4_edits.layout_refusal(self.delay))


if __name__ == '__main__':
    unittest.main()
