# Tests of three faults found in uncompressed (PCM) sound by an independent review of the time-ordered layout (D-601, refines D-597).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the web-optimised step may store the samples of every track in playing-time order (D-594). For uncompressed
# sound that re-groups the samples into other chunks, and FFmpeg cuts PCM packets by chunk, so the packets of the copy differ in
# number from the original's although every byte and every sound is the same. The chapter save compared packet by packet and
# refused ordinary MOV files (H.264 with 16-bit PCM) with "The pictures or sound of the copy differ". Also: a second set named
# PCM_FORMATS hid the first and broke µ-law and A-law files, and 24-bit ISO PCM (ipcm) was taken to have 16-bit values.
"""PCM sound: chapter saves are not refused, µ-law and A-law files still work, and 24-bit ISO PCM has the right frame size."""
# os sets the web-optimised setting.
import os
# shutil copies files and removes the working folder.
import shutil
# struct reads the sample description.
import struct
# subprocess runs ffmpeg.
import subprocess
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
import test_mp4_layout_interleave as interleave  # noqa: E402
import web_optimised  # noqa: E402

# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# Make a clip with the picture from H.264 and the sound from the given codec. Inputs: the output path, the seconds, the sound
# codec name and the channel count. Runs ffmpeg.
def make_clip(path, seconds, codec, channels=2):
    """Write path: a small H.264 picture with `seconds` of noise stored with the sound codec (index at the end)."""
    # Quiet, no stdin, overwrite; strict -2 lets MP4 take PCM.
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=25:d={seconds}',
              '-f', 'lavfi', '-i', f'anoisesrc=d={seconds}:r=48000:seed=7', '-ac', str(channels), '-c:v', 'libx264',
              '-preset', 'ultrafast', '-c:a', codec, '-strict', '-2', path)
    # Hand back.
    return path


# The hash of all stored bytes of the sound track (stream 1), ignoring edit lists.
def sound_bytes(path):
    """SHA-256 text of every stored byte of track 1."""
    # The shared helper.
    return mp4_edits._track_bytes(media.FFMPEG, path, 1)


# A chapter save of an ordinary MOV with uncompressed sound, with the web-optimised setting on, must work (it was refused).
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class PcmChapterSaveTests(unittest.TestCase):
    # One private working folder for the class.
    @classmethod
    def setUpClass(cls):
        # The folder.
        cls.root = Path(tempfile.mkdtemp(prefix='pcmsave-'))
        # A counter for the case folders.
        cls.count = 0

    # Remove the working folder.
    @classmethod
    def tearDownClass(cls):
        # Delete everything made here.
        shutil.rmtree(cls.root, ignore_errors=True)

    # Build a MOV of the codec with two chapters, save one more chapter with the setting on, and check the result.
    def check_save(self, codec, seconds):
        # A folder of its own.
        type(self).count += 1
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        # The file, larger than 8 MiB so the new chapter text lies far from the picture.
        path = make_clip(folder / 'clip.mov', seconds, codec)
        self.assertGreater(path.stat().st_size, 8 << 20)
        # Two chapters first, so the saver has a chapter list to add to.
        chapter_mp4.write_chapters(path, [(i * 10 ** 9, (i + 1) * 10 ** 9, {'en': f'C{i}'}) for i in range(2)], ['en'])
        # What the sound is before.
        before = sound_bytes(path)

        # The edit: one more chapter.
        def add(document):
            # The chapter list.
            held = document['editions'][0]['chapters']
            # Append one at 2 s.
            held.append(chapters.new_chapter(2000 * 1_000_000, [{'name': 'Added', 'language': 'en'}]))
        # Save with the setting on, without the worker's progress output.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress'):
            # This raised "The pictures or sound of the copy differ from the original" before D-601.
            saving.Saver(folder).save(path, add)
        # The sound is byte for byte the same, three chapters are there, the index is in front and the tracks are in order.
        self.assertEqual(sound_bytes(path), before)
        self.assertEqual(len(saving.Saver(folder).read(path)[0]['editions'][0]['chapters']), 3)
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assertIsNone(mp4_edits.layout_problem(path))

    # Scenario: H.264 with 16-bit PCM.
    def test_a_chapter_save_of_a_mov_with_16_bit_pcm_is_not_refused(self):
        # About 11 MB.
        self.check_save('pcm_s16le', 60)

    # Scenario: H.264 with 24-bit PCM.
    def test_a_chapter_save_of_a_mov_with_24_bit_pcm_is_not_refused(self):
        # About 10 MB.
        self.check_save('pcm_s24le', 36)


# µ-law and A-law sound must still be web-optimised, packets unchanged (they were refused after the format sets clashed).
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class LawSoundTests(unittest.TestCase):
    # Scenario: mono and stereo files of both laws.
    def test_mu_law_and_a_law_files_are_web_optimised_with_the_same_packets(self):
        # A folder of its own.
        root = Path(tempfile.mkdtemp(prefix='law-'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        # Each law and channel count.
        for codec in ('pcm_mulaw', 'pcm_alaw'):
            for channels in (1, 2):
                # The file.
                path = make_clip(root / f'{codec}-{channels}.mov', 12, codec, channels)
                # Its samples before.
                before = probe.sample_hashes(path)
                # The step.
                lines = []
                self.assertEqual(web_optimised.optimise(path, say=lines.append, setting=True), 'done', (codec, channels, lines))
                # Index in front, same samples, valid file.
                self.assertTrue(library.movie_layout(path)['fast_start'])
                self.assertEqual(probe.sample_hashes(path), before)
                # The frame size is not guessed for these formats.
                self.assertIsNone(mp4_edits._pcm_frame_size(self.stsd_of(path)))

    # The sample description box of the sound track of a file.
    def stsd_of(self, path):
        # The movie index payload.
        with open(path, 'rb') as file:
            boxes = mp4_edits._top_boxes(file)
            movie = next(item for item in boxes if item[0] == b'moov')
            file.seek(movie[1] + movie[3])
            body = file.read(movie[2] - movie[3])
        # The second track is the sound.
        traks = [value for kind, value in library.atoms(body) if kind == b'trak']
        table = dict(library.atoms(dict(library.atoms(dict(library.atoms(dict(library.atoms(traks[1]))[b'mdia']))[b'minf']))[b'stbl']))
        # Its payload.
        return table[b'stsd']


# 24-bit ISO PCM (ipcm): the real bits are in 'pcmC', so a small track at the end must still be brought next to the picture and
# a damaged sound byte must be caught.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class Pcm24BitMp4Tests(unittest.TestCase):
    # Scenario: the whole path.
    def test_a_24_bit_ipcm_file_with_a_track_at_the_end_is_time_ordered_and_damage_is_caught(self):
        # A folder of its own.
        root = Path(tempfile.mkdtemp(prefix='ipcm-'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        # 24 s of 640x360 picture at 6 Mbit/s with 24-bit PCM.
        clip = root / 'clip.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=24',
                  '-f', 'lavfi', '-i', 'anoisesrc=d=24:r=48000:seed=3', '-ac', '2', '-c:v', 'libx264', '-b:v', '6M',
                  '-maxrate', '6M', '-bufsize', '12M', '-c:a', 'pcm_s24le', '-strict', '-2', clip)
        # A donor text track, and the clip with a small track at the very end.
        srt = root / 'donor.srt'
        srt.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n\n', encoding='utf-8')
        donor = root / 'donor.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', srt, '-c:s', 'mov_text', donor)
        path = interleave.add_tail_track(clip, donor, root / 'tail.mp4', 24)
        # The description says 6 bytes a frame (2 channels of 3 bytes), not 4 (16-bit).
        self.assertEqual(mp4_edits._pcm_frame_size(LawSoundTests.stsd_of(self, path)), 6)
        # The samples before, then the step.
        before = probe.sample_hashes(path)
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # Same samples; the small track now lies next to the picture.
        self.assertEqual(probe.sample_hashes(path), before)
        for number, (gap, seconds) in probe.separation(path).items():
            self.assertLessEqual(gap, interleave.MAX_GAP_BYTES, f'track {number} lies {gap} bytes from the picture')
            self.assertLessEqual(seconds, interleave.MAX_GAP_SECONDS, f'track {number} lies {seconds} s from the picture')
        # A damaged byte in the last sound sample changes the digest.
        good = mp4_edits._digest_tracks(path)
        sound = next(item for item in probe.read_tracks(path) if item['handler'] == 'soun')
        offset, length, _, _, _ = sound['chunks'][-1]
        with open(path, 'r+b') as file:
            file.seek(offset + length - 1)
            byte = file.read(1)
            file.seek(offset + length - 1)
            file.write(bytes([byte[0] ^ 0xFF]))
        self.assertNotEqual(mp4_edits._digest_tracks(path), good)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
