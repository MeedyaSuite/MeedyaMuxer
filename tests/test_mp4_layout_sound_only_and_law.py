# Tests that sound-only PCM files and trimmed mu-law, A-law and NONE-tagged PCM MOVs are saved (D-608).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: a chapter save compares the packets of the copy with the original's. PCM sound is compared as one hash of its bytes,
# so the packet check leaves PCM out; a file whose only streams are PCM sound then left FFmpeg nothing to read and the save was refused
# ("The packets of the file could not be read to check the copy"). And the trimmed-sound rule (D-605) only covered the formats with
# a fixed frame size, so a start-trimmed mu-law, A-law or NONE-tagged MOV was still re-ordered and then refused.
"""Sound-only PCM files, trimmed mu-law, A-law and NONE-tagged PCM MOVs, and a speed-changed sound edit."""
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
import remux_helper as worker  # noqa: E402

# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# Replace the sample format code of the sound description of a file in place. Input: the path, the old and the new four letters.
def retag_sound(path, old, new):
    """Change the first sample description format of the last track (the sound) from `old` to `new`."""
    # The whole file's bytes.
    data = bytearray(Path(path).read_bytes())
    # The last occurrence inside the movie box (the sound track comes last).
    at = data.rfind(old, data.rfind(b'moov'))
    # It must be there.
    assert at > 0
    # Rewrite it.
    data[at:at + 4] = new
    # Write back.
    Path(path).write_bytes(bytes(data))


# Set the speed field of the last entry of the last edit list box (the sound's) in place. Input: the path and the speed (16.16).
def set_speed(path, speed):
    """Patch the media rate of the sound's last edit."""
    # The whole file's bytes.
    data = bytearray(Path(path).read_bytes())
    # The last edit list box.
    at = data.rindex(b'elst')
    # Version 0 only (what FFmpeg writes here).
    assert data[at + 4] == 0
    # The entry count follows the type (4) and the version and flags (4).
    count = struct.unpack_from('>I', data, at + 8)[0]
    # The last entry (12 bytes: length, media time, speed) holds the real play of the sound after any delay.
    place = at + 12 + 12 * (count - 1) + 8
    # Set its speed.
    data[place:place + 4] = struct.pack('>I', speed)
    # Write back.
    Path(path).write_bytes(bytes(data))


# The saving paths on sound-only and trimmed law files.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class SoundOnlyAndLawTests(unittest.TestCase):
    # One private working folder, and the source clips, for the class.
    @classmethod
    def setUpClass(cls):
        # The folder.
        cls.root = Path(tempfile.mkdtemp(prefix='soundlaw-'))
        # A counter for the case folders.
        cls.count = 0
        # Sound only: 16-bit PCM in a MOV (sowt), and 24-bit PCM in an MP4 (ipcm).
        cls.sowt = cls.root / 'sowt.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'anoisesrc=d=25:r=48000:seed=3', '-ac', '2',
                  '-c:a', 'pcm_s16le', cls.sowt)
        cls.ipcm = cls.root / 'ipcm.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'anoisesrc=d=25:r=48000:seed=4', '-ac', '2',
                  '-c:a', 'pcm_s24le', '-strict', '-2', cls.ipcm)
        # Chapters in the sowt file (the other has none): both are tested.
        cls.sowt_chaptered = cls.root / 'sowt_chaptered.mov'
        shutil.copyfile(cls.sowt, cls.sowt_chaptered)
        chapter_mp4.write_chapters(cls.sowt_chaptered, [(i * 10 ** 9, (i + 1) * 10 ** 9, {'en': f'C{i}'}) for i in range(2)], ['en'])
        # A 60 s H.264 clip with a key frame every 10 s, with each of the sound codecs, whole and start-trimmed.
        cls.whole, cls.trimmed = {}, {}
        for name, codec in (('ulaw', 'pcm_mulaw'), ('alaw', 'pcm_alaw'), ('none', 'pcm_u8')):
            # The whole clip.
            whole = cls.root / f'{name}.mov'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=60', '-f', 'lavfi',
                      '-i', 'anoisesrc=d=60:r=48000:seed=7', '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '250', '-c:a', codec,
                      '-strict', '-2', whole)
            # Start-trimmed by a stream copy (an edit list starting part-way through the sound).
            trimmed = cls.root / f'{name}_trim.mov'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', '7.3', '-i', whole, '-c', 'copy', trimmed)
            # The NONE-tagged copy: the same PCM bytes under the format code NONE.
            if name == 'none':
                retag_sound(whole, b'raw ', b'NONE')
                retag_sound(trimmed, b'raw ', b'NONE')
            # Chapters so the saver has a list.
            for clip in (whole, trimmed):
                chapter_mp4.write_chapters(clip, [(i * 10 ** 9, (i + 1) * 10 ** 9, {'en': f'C{i}'}) for i in range(2)], ['en'])
            cls.whole[name], cls.trimmed[name] = whole, trimmed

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

    # The stored bytes of every track as a list of hashes, ignoring edit lists.
    def stored(self, path, tracks):
        # One hash per track.
        return [mp4_edits._track_bytes(media.FFMPEG, path, number) for number in range(tracks)]

    # The number of chunks of the sound (last) track.
    def sound_chunks(self, path):
        # The shared probe.
        import mp4_layout_probe as probe
        # The sound track's chunk list.
        return len([track for track in probe.read_tracks(path) if track['handler'] == 'soun'][0]['chunks'])

    # Chapter save, title edit and metadata save of a file. Input: the clip, its track count and whether to include the metadata save (it needs a picture track: a sound-only file is refused there for any codec, a separate limit). Output: list of (saved, before, lines).
    def three_ways(self, clip, tracks, metadata=True):
        # The results.
        results = []
        # Chapter save: one chapter added (a chapter list is made when there is none).
        folder, path = self.fresh(clip)
        before = self.stored(path, tracks)
        lines = []

        # The edit.
        def add(document):
            # A first edition when there is none.
            if not document['editions']:
                document['editions'].append(chapters.new_edition())
            # One more chapter.
            document['editions'][0]['chapters'].append(chapters.new_chapter(2000 * 1_000_000, [{'name': 'Added', 'language': 'en'}]))
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress', lambda *a, **k: lines.append(str(a[-1]))):
            saving.Saver(folder).save(path, add)
        results.append(('chapter save', path, before, lines))
        # Title edit.
        folder, path = self.fresh(clip)
        lines = []
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress', lambda *a, **k: lines.append(str(a[-1]))):
            worker.edit_mp4_titles(path, worker.probe(path), worker.file_revision(path))
        results.append(('title edit', path, before, lines))
        # No metadata save for a file without a picture.
        if not metadata:
            # Done.
            return results
        # Metadata save to a destination folder.
        folder, source = self.fresh(clip)
        lines = []
        movie = worker.probe(source)
        record = library.from_embedded(source, lambda _: movie)
        document = worker.metadata_editor_document(source, movie, record)
        state = worker.track_editor_state(source, movie, document['tracks'])
        (folder / 'saved').mkdir()
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'confirm_completion'), \
                patch.object(worker, 'progress', lambda *a, **k: lines.append(str(a[-1]))), patch('sys.stdout', new_callable=io.StringIO):
            worker.save_metadata_editor(source, record, document, {'revision': document['revision'], 'destination': str(folder / 'saved'),
                                                                   'fields': {'title': 'Edited'}, 'tracks': {}}, None, None, state)
        saved = list((folder / 'saved').glob(f'*/{source.name}'))
        self.assertEqual(len(saved), 1)
        results.append(('metadata save', saved[0], before, lines))
        # All three.
        return results

    # Scenario: a file with only PCM sound (S1): all three saves succeed and the stored sound is unchanged.
    def test_sound_only_pcm_files_save(self):
        # sowt MOV (with and without chapters) and 24-bit ipcm MP4.
        for clip in (self.sowt, self.sowt_chaptered, self.ipcm):
            for way, path, before, _lines in self.three_ways(clip, 1, False):
                with self.subTest(clip=clip.name, way=way):
                    # The same stored sound.
                    self.assertEqual(self.stored(path, 1), before)

    # Scenario: start-trimmed law and NONE-tagged files keep the old order through all three saves, and say so.
    def test_trimmed_law_and_none_files_keep_the_old_order(self):
        # Each codec.
        for name, clip in self.trimmed.items():
            # The judgement itself is the stable sentence.
            self.assertEqual(mp4_edits.layout_refusal(clip), mp4_edits.TRIMMED_PCM_REASON, name)
            # The chunks before.
            chunks = self.sound_chunks(clip)
            for way, path, before, lines in self.three_ways(clip, 2):
                with self.subTest(clip=name, way=way):
                    # Same stored pictures and sound, index in front, sound chunks as they were, and the Run Log says why.
                    self.assertEqual(self.stored(path, 2), before)
                    self.assertTrue(library.movie_layout(path)['fast_start'])
                    self.assertEqual(self.sound_chunks(path), chunks)
                    self.assertTrue(any('old order' in line and 'trimmed' in line for line in lines), lines)

    # Scenario: the same files untrimmed are still re-ordered (not refused for trimming).
    def test_untrimmed_law_files_are_still_reordered(self):
        # Each codec.
        for name, clip in self.whole.items():
            with self.subTest(clip=name):
                # Not judged trimmed.
                self.assertIsNone(mp4_edits.layout_refusal(clip))
        # The mu-law one: the sound chunks change when the data is re-ordered.
        folder, path = self.fresh(self.whole['ulaw'])
        chunks, lines = self.sound_chunks(path), []

        # One more chapter.
        def add(document):
            document['editions'][0]['chapters'].append(chapters.new_chapter(2000 * 1_000_000, [{'name': 'Added', 'language': 'en'}]))
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress', lambda *a, **k: lines.append(str(a[-1]))):
            saving.Saver(folder).save(path, add)
        self.assertNotEqual(self.sound_chunks(path), chunks)
        self.assertFalse(any('trimmed' in line for line in lines), lines)

    # Scenario: a sound edit that plays at another speed is not "the whole sound" (the rule's comment said so; now the code does).
    def test_a_speed_change_counts_as_trimmed(self):
        # A small clip with no chapters (so the sound's edit list is the last one), with a half-second delay before the sound.
        folder = self.root / 'speed'
        folder.mkdir(exist_ok=True)
        base = folder / 'base.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=5', '-f', 'lavfi', '-i',
                  'anoisesrc=d=5:r=48000', '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'pcm_mulaw', base)
        offset = folder / 'offset.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-itsoffset', '0.5', '-i', base, '-i', base, '-map', '1:v', '-map', '0:a',
                  '-c', 'copy', offset)
        # A delay only: still whole.
        self.assertIsNone(mp4_edits.layout_refusal(offset))
        # Change the speed of the sound's real edit.
        set_speed(offset, 0x00020000)
        self.assertEqual(mp4_edits.layout_refusal(offset), mp4_edits.TRIMMED_PCM_REASON)


if __name__ == '__main__':
    unittest.main()
