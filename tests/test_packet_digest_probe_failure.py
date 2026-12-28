# Tests that the "every packet" check of a chapter save never passes by checking nothing when ffprobe fails (D-610).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: after a save, packet_digest hashes every packet of the copy and of the original and the two must match. It asks
# ffprobe for the stream list first. When ffprobe crashed or printed `{}` the list read as empty, FFmpeg was never run, both sides
# got the hash of nothing and a damaged copy replaced the original. These tests make ffprobe's stream list fail, flip one bit in the
# working copy and require the save to be refused with the original untouched.
"""packet_digest and real chapter saves with a failing ffprobe stream list."""
# os sets the web-optimised setting.
import os
# shutil copies files and removes the working folder.
import shutil
# subprocess is patched to make ffprobe or FFmpeg fail.
import subprocess
# sys sets the import path.
import sys
# tempfile makes the private working folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch changes a function for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
# The code under test and the fixtures (late imports are intended).
import chapter_fixtures as fx  # noqa: E402
import chapter_mp4  # noqa: E402
import chapter_save  # noqa: E402
import chapter_saving as saving  # noqa: E402
import chapters  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_layout_probe as probe  # noqa: E402

# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and bool(fx.TOOLS['ffprobe']) and media.has_encoder('libx264')
# The real subprocess.run and Popen, kept before any patching.
REAL_RUN, REAL_POPEN = subprocess.run, subprocess.Popen
# The ways ffprobe's stream list can fail: (name, exit status, printed text).
FAILURES = (('exit 1, nothing printed', 1, b''), ('exit 1, empty object', 1, b'{ }'), ('exit 0, empty object', 0, b'{}'),
            ('exit 0, invalid JSON', 0, b'not json'), ('exit 0, no streams', 0, b'{"streams": []}'))


# Whether a command is the packet check's stream-list question to ffprobe. Input: the command. Output: True or False.
def is_stream_list(command):
    """True for ffprobe asked for the streams and their timed_thumbnails flag."""
    # The words of the command.
    words = [str(part) for part in command]
    # ffprobe, and the one query that mentions timed_thumbnails.
    return 'ffprobe' in Path(words[0]).name and any('timed_thumbnails' in word for word in words)


# A replacement for subprocess.run whose stream-list question fails. Input: the exit status and the printed text. Output: a function.
def failing_run(status, printed):
    """Make a subprocess.run that answers only the stream-list question with the given failure."""
    # The replacement.
    def run(command, *args, **kwargs):
        # The failing answer for the stream list.
        if not isinstance(command, str) and is_stream_list(command):
            return subprocess.CompletedProcess(command, status, printed, b'')
        # Everything else is real.
        return REAL_RUN(command, *args, **kwargs)
    # Hand it back.
    return run


# A Popen that runs `false` instead of FFmpeg's packet listing (framemd5), so FFmpeg fails too.
class FfmpegFails(REAL_POPEN):
    """subprocess.Popen whose framemd5 listing cannot run."""

    # Input: the command and the usual arguments.
    def __init__(self, command, *args, **kwargs):
        # The listing fails; all else is real.
        super().__init__(['/usr/bin/false'] if 'framemd5' in [str(part) for part in command] else command, *args, **kwargs)


# Flip one bit inside the second chunk of the first picture or sound track of an MP4 or MOV. Input: the path.
def flip_in_media(path):
    """Damage one bit of the stored media of an MP4 or MOV."""
    # The first picture or sound track's second chunk: (offset, length, ...).
    offset, length = [track for track in probe.read_tracks(path) if track['handler'] in ('soun', 'vide')][0]['chunks'][1][:2]
    # The bytes.
    data = bytearray(Path(path).read_bytes())
    # One bit.
    data[offset + length // 2] ^= 1
    # Back.
    Path(path).write_bytes(bytes(data))


# The edit used by every save: one chapter added (a list is made when there is none).
def add_chapter(document):
    """Add a chapter at 2 s (and a first one, so a lone chapter is not made)."""
    # A first edition when there is none.
    if not document['editions']:
        document['editions'].append(chapters.new_edition())
    # The chapter list.
    rows = document['editions'][0]['chapters']
    # One more chapter.
    rows.append(chapters.new_chapter(2000 * 1_000_000, [{'name': 'Added', 'language': 'en'}]))
    # A lone chapter is not allowed, so add neighbours.
    if len(rows) == 1:
        rows.insert(0, chapters.new_chapter(0, [{'name': 'First', 'language': 'en'}]))
        rows.append(chapters.new_chapter(8 * 10 ** 9, [{'name': 'Third', 'language': 'en'}]))


# Saves with a failing ffprobe stream list.
@unittest.skipUnless(READY, 'FFmpeg with x264 and ffprobe are needed')
class PacketDigestProbeFailureTests(unittest.TestCase):
    # One private working folder, and the source clips, for the class.
    @classmethod
    def setUpClass(cls):
        # The folder.
        cls.root = Path(tempfile.mkdtemp(prefix='probefail-'))
        # A counter for the case folders.
        cls.count = 0
        # The clips by name.
        cls.clips = {}
        # H.264 with AAC and with PCM in MOV, an MKV of the first, and a sound-only sowt MOV.
        picture = ['-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=12']
        sound = ['-f', 'lavfi', '-i', 'anoisesrc=d=12:r=48000:seed=5']
        for name, codec in (('aac.mov', ['-c:a', 'aac']), ('pcm.mov', ['-c:a', 'pcm_s16le']), ('aac.mkv', ['-c:a', 'aac'])):
            clip = cls.root / name
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *picture, *sound, '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast',
                      '-g', '25', *codec, clip)
            cls.clips[name] = clip
        only = cls.root / 'only.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *sound, '-ac', '2', '-c:a', 'pcm_s16le', only)
        cls.clips['only.mov'] = only

    # Remove the working folder.
    @classmethod
    def tearDownClass(cls):
        # Delete everything made here.
        shutil.rmtree(cls.root, ignore_errors=True)

    # A fresh copy of a clip in a folder of its own. Input: the clip's name. Output: (folder, copy).
    def fresh(self, name):
        # A folder of its own.
        type(self).count += 1
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        # The copy.
        copy = folder / name
        shutil.copyfile(self.clips[name], copy)
        # Both.
        return folder, copy

    # One chapter save, with the working copy damaged by one bit and ffprobe's stream list failing. Input: the clip's name and the
    # failure (or None for a working ffprobe) and whether to damage. Output: (error text or None, whether the original is unchanged).
    def save(self, name, failure, damage=True, popen=None):
        # The folder and copy.
        folder, path = self.fresh(name)
        # The original's bytes.
        raw = path.read_bytes()
        # Patches: the web-optimised setting, the stream-list failure, and the damage.
        patches = [patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'})]
        if failure:
            patches.append(patch.object(subprocess, 'run', failing_run(failure[1], failure[2])))
        if popen:
            patches.append(patch.object(subprocess, 'Popen', popen))
        if damage and name.endswith('.mkv'):
            # After mkvpropedit writes the chapters, flip a bit in the middle of the staged copy.
            real = chapter_save.run_tool

            def tool(arguments, allowed=(0,)):
                # The real call.
                result = real(arguments, allowed)
                # After the chapters are written, damage the staged file.
                if 'mkvpropedit' in str(arguments[0]) and '--chapters' in [str(part) for part in arguments]:
                    data = bytearray(Path(arguments[1]).read_bytes())
                    data[len(data) // 2] ^= 1
                    Path(arguments[1]).write_bytes(bytes(data))
                return result
            patches.append(patch.object(chapter_save, 'run_tool', tool))
        elif damage:
            # After the index is written into the staged MOV, flip a bit in its media.
            real_write = chapter_mp4.write_chapters

            def write(staged, *args, **kwargs):
                # The real write.
                result = real_write(staged, *args, **kwargs)
                # Damage the staged copy.
                flip_in_media(Path(result))
                return result
            patches.append(patch.object(chapter_mp4, 'write_chapters', write))
        # Run the save.
        error = None
        try:
            # Enter every patch.
            for item in patches:
                item.start()
            saving.Saver(folder).save(path, add_chapter)
        except Exception as problem:   # the refusal is what is measured
            error = f'{type(problem).__name__}: {problem}'
        finally:
            # Leave every patch.
            for item in patches:
                item.stop()
        # The result.
        return error, path.read_bytes() == raw

    # Scenario: the packet check of two different files must differ whatever ffprobe's stream list does (FFmpeg then does the listing).
    def test_digests_of_different_files_differ_when_the_stream_list_fails(self):
        # Each failure, and both route types (keep_times False and True).
        for failure in FAILURES:
            for keep in (False, True):
                with self.subTest(failure=failure[0], keep=keep), patch.object(subprocess, 'run', failing_run(failure[1], failure[2])):
                    # Two different films.
                    one = chapter_save.packet_digest(self.clips['aac.mov'], fx.TOOLS, keep)
                    two = chapter_save.packet_digest(self.clips['pcm.mov'], fx.TOOLS, keep)
                    # Not the hash of nothing, and not equal.
                    self.assertNotEqual(one, two)
                    self.assertNotEqual(one, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')

    # Scenario: ffprobe and FFmpeg both fail: the check refuses instead of hashing nothing.
    def test_both_tools_failing_refuses(self):
        # Each failure.
        for failure in FAILURES:
            with self.subTest(failure=failure[0]), patch.object(subprocess, 'run', failing_run(failure[1], failure[2])), \
                    patch.object(subprocess, 'Popen', FfmpegFails):
                # The check cannot be done.
                with self.assertRaises(ValueError):
                    chapter_save.packet_digest(self.clips['aac.mov'], fx.TOOLS, True)

    # Scenario: a sound-only PCM file's check still works with a working ffprobe (the listing is skipped, the whole-sound hash runs).
    def test_sound_only_pcm_still_digests_with_a_working_ffprobe(self):
        # A digest is made, and it is not the hash of nothing.
        digest = chapter_save.packet_digest(self.clips['only.mov'], fx.TOOLS, True)
        self.assertNotEqual(digest, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')

    # Scenario: a damaged copy is refused and the original is untouched, for every file type and every failure of the stream list.
    def test_a_damaged_copy_is_refused_when_the_stream_list_fails(self):
        # MOV with AAC, MOV with PCM, and MKV.
        for name in ('aac.mov', 'pcm.mov') + (('aac.mkv',) if fx.HAVE_MKV else ()):
            for failure in FAILURES:
                with self.subTest(file=name, failure=failure[0]):
                    # The save.
                    error, intact = self.save(name, failure)
                    # Refused, with the original untouched.
                    self.assertIsNotNone(error, 'a damaged copy was saved')
                    self.assertTrue(intact)

    # Scenario: with the stream list failing and FFmpeg failing too, the save is refused and the original is untouched.
    def test_both_failing_in_a_save_is_refused(self):
        # MOV with AAC.
        error, intact = self.save('aac.mov', FAILURES[0], damage=False, popen=FfmpegFails)
        self.assertIsNotNone(error)
        self.assertTrue(intact)

    # Scenario: with a working ffprobe a damaged copy is refused and an undamaged one is saved.
    def test_working_ffprobe_refuses_damage_and_saves_clean_copies(self):
        # Each file type.
        for name in ('aac.mov', 'pcm.mov') + (('aac.mkv',) if fx.HAVE_MKV else ()):
            with self.subTest(file=name, damaged=True):
                # Damaged: refused.
                error, intact = self.save(name, None, True)
                self.assertIsNotNone(error)
                self.assertTrue(intact)
            with self.subTest(file=name, damaged=False):
                # Undamaged: saved (the file changes).
                error, intact = self.save(name, None, False)
                self.assertIsNone(error)
                self.assertFalse(intact)

    # Scenario: a sound-only PCM MOV is saved when ffprobe works (D-608 still holds).
    def test_sound_only_pcm_is_saved(self):
        # The save.
        error, intact = self.save('only.mov', None, False)
        self.assertIsNone(error)
        self.assertFalse(intact)


# Allow running this file directly with python3.
if __name__ == '__main__':
    unittest.main()
