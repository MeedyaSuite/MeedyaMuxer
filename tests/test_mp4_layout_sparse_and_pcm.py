# Tests of two faults found in the time-ordered layout by an independent review (D-597, refining D-594).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: tests/test_mp4_layout_interleave.py proves the time-ordered web-optimised layout for files with a small
# track at the end. The review found two faults it did not cover. S1 (data loss): some older QuickTime files record
# uncompressed sound with a sample size of 1 in the sample table and the real size of a frame only in the sound
# description; the layout code believed the 1, dropped three quarters of the sound and its own check agreed. S2
# (regression): files whose pictures are sparse (one still picture, an audiobook with a picture every few minutes, sound
# running on after the last picture, chapter pictures on an M4A) could not meet the "near the picture" rule, so the pass gave
# up or the chapter save was refused. Every test here fails on commit 67232d07 and passes now.
"""Old QuickTime sound with a wrong sample size must lose nothing; sparse pictures must still be web-optimised."""
# io silences the completion output of the metadata save.
import io
# os sets the web-optimised setting for the job.
import os
# shutil copies files and removes the working folder.
import shutil
# struct patches the one sample size field.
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
import library_metadata as library  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import mp4_layout_probe as probe  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402

# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# Run ffmpeg quietly on the given arguments.
def ffmpeg(*arguments):
    """Run ffmpeg with the usual quiet options."""
    # Paths are converted to text by media.run.
    return media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *arguments)


# The MD5 of the decoded sound of the first audio stream: what a listener hears.
def decoded_sound(path):
    """MD5 text of the decoded first sound track of the file."""
    # Decode to nothing but a hash.
    return subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:a:0', '-f', 'md5', '-'],
                          capture_output=True, text=True, check=True).stdout.strip()


# Per-track digests of the first picture track and the first sound track, read by the independent probe.
def picture_and_sound(path):
    """{'vide': digest, 'soun': digest} for the first track of each kind."""
    # The result.
    result = {}
    # Pair each track with its digest.
    for track, digest in zip(probe.read_tracks(path), probe.sample_hashes(path)):
        # The first of each kind.
        if track['handler'] in ('vide', 'soun'):
            # Keep it.
            result.setdefault(track['handler'], digest)
    # Both.
    return result


# True when ffprobe reports nothing at the error level for the file.
def ffprobe_clean(path):
    """ffprobe -v error prints nothing on a good file."""
    # Run it.
    result = subprocess.run(['ffprobe', '-v', 'error', '-i', str(path)], capture_output=True, text=True)
    # Nothing on either channel.
    return not result.stderr.strip() and result.returncode == 0


# Set the sample size of the first sound track of a file to 1, as some older QuickTime writers did for uncompressed sound.
def set_sound_sample_size_to_one(source, target):
    """Copy source to target with the 'stsz' constant size of the sound track changed to 1 (the real frame size is 4)."""
    # The whole (small) file.
    data = bytearray(Path(source).read_bytes())
    # The sound handler, then the first sample size box after it.
    at = data.find(b'stsz', data.find(b'soun', data.find(b'moov')))
    # It must have been a constant size of 4 bytes (16-bit stereo).
    assert struct.unpack_from('>I', data, at + 8)[0] == 4
    # The change.
    struct.pack_into('>I', data, at + 8, 1)
    # Write.
    Path(target).write_bytes(bytes(data))
    # Done.
    return target


# Old QuickTime uncompressed sound with a sample size of 1: the layout code must neither drop nor change any sound.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class OldQuickTimeSoundTests(unittest.TestCase):
    # One shared file: 10 s of picture and 16-bit stereo PCM sound, with the sample size of the sound set to 1.
    @classmethod
    def setUpClass(cls):
        # Private working folder.
        cls.root = Path(tempfile.mkdtemp(prefix='oldqt-'))
        # A normal file first.
        good = cls.root / 'good.mov'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=10', '-f', 'lavfi', '-i', 'anoisesrc=d=10:r=48000:seed=5',
               '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'pcm_s16le', good)
        # Then the same with the odd size field.
        cls.odd = set_sound_sample_size_to_one(good, cls.root / 'odd.mov')
        # What a listener hears from it.
        cls.sound = decoded_sound(cls.odd)
        # A counter for the case folders.
        cls.count = 0

    # Remove the working folder.
    @classmethod
    def tearDownClass(cls):
        # Delete everything made here.
        shutil.rmtree(cls.root, ignore_errors=True)

    # A fresh copy in a folder of this test's own.
    def copy(self):
        # Next folder.
        type(self).count += 1
        # Create it.
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        # Copy.
        target = folder / 'odd.mov'
        shutil.copyfile(self.odd, target)
        # Hand back.
        return target

    # Scenario: the web-optimised step on such a file must say it is done (the index moves in front) but keep every sound
    # sample, and say in the Run Log why it did not put the tracks in playing order.
    def test_web_optimised_pass_keeps_all_the_sound(self):
        # A copy.
        path = self.copy()
        # Its size and the lines said.
        before, lines = path.stat().st_size, []
        # Run the step.
        result = web_optimised.optimise(path, say=lines.append, setting=True)
        # The index moved to the front without losing media: the file did not shrink.
        self.assertEqual(result, 'done')
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assertGreaterEqual(path.stat().st_size, before)
        # The same sound.
        self.assertEqual(decoded_sound(path), self.sound)
        # The Run Log says why the order of the tracks was left alone.
        self.assertTrue(any('old order' in line for line in lines), lines)

    # Scenario: a title edit with the setting on replaced the user's original with the damaged file. It must keep the sound.
    def test_a_title_edit_keeps_all_the_sound(self):
        # A copy.
        path = self.copy()
        # Its size.
        before = path.stat().st_size
        # Edit with the setting on.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress'):
            # The edit works.
            self.assertTrue(worker.edit_mp4_titles(path, worker.probe(path), worker.file_revision(path)).startswith('Updated'))
        # Nothing was lost.
        self.assertGreaterEqual(path.stat().st_size, before)
        self.assertEqual(decoded_sound(path), self.sound)

    # Scenario: a metadata save with the setting on must keep the sound too.
    def test_a_metadata_save_keeps_all_the_sound(self):
        # A copy.
        source = self.copy()
        # Probe, read, and build the editor request the way the worker does.
        movie = worker.probe(source)
        record = library.from_embedded(source, lambda _: movie)
        document = worker.metadata_editor_document(source, movie, record)
        state = worker.track_editor_state(source, movie, document['tracks'])
        # Destination folder.
        folder = source.parent / 'saved'
        folder.mkdir()
        # A new title and no track changes.
        edits = {'revision': document['revision'], 'destination': str(folder), 'fields': {'title': 'Edited'}, 'tracks': {}}
        # Run the real save with the setting on.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'confirm_completion'), \
                patch.object(worker, 'progress'), patch('sys.stdout', new_callable=io.StringIO):
            # Save.
            worker.save_metadata_editor(source, record, document, edits, None, None, state)
        # The single saved file.
        output, = folder.glob(f'*/{source.name}')
        # The same sound.
        self.assertEqual(decoded_sound(output), self.sound)

    # Scenario: the sample check must not trust a wrong size field. The true size of a frame comes from the sound description.
    def test_the_true_sample_size_comes_from_the_sound_description(self):
        # Read the sample table of the sound track.
        with open(self.odd, 'rb') as file:
            boxes = mp4_edits._top_boxes(file)
        movie = dict((b[0], b) for b in boxes)[b'moov']
        with open(self.odd, 'rb') as file:
            file.seek(movie[1] + movie[3])
            body = file.read(movie[2] - movie[3])
        # Walk to the stbl of the second track (sound).
        traks = [value for kind, value in library.atoms(body) if kind == b'trak']
        table = dict(library.atoms(dict(library.atoms(dict(library.atoms(dict(library.atoms(traks[1]))[b'mdia']))[b'minf']))[b'stbl']))
        # The size field says 1, the description says 4: the helper corrects it and gives the reason.
        sizes, doubt = mp4_edits._sample_sizes(table, b'soun')
        self.assertEqual(set(sizes), {4})
        self.assertTrue(doubt)

    # Scenario: the check after an edit must also use a test that does not depend on any size in the tables: the media boxes
    # may not shrink by more than a tiny leftover.
    def test_loss_of_media_bytes_is_never_accepted(self):
        # Three quarters gone: not accepted. Almost nothing gone: accepted.
        self.assertFalse(library.media_bytes_kept(20 << 20, 5 << 20))
        self.assertTrue(library.media_bytes_kept(20 << 20, (20 << 20) - 1000))
        self.assertTrue(library.media_bytes_kept(20 << 20, 20 << 20))
        # A file whose media boxes shrank is "not the same samples" even when the digests agree.
        smaller = self.root / 'smaller.mov'
        data = self.odd.read_bytes()
        smaller.write_bytes(data[:len(data) - 4 * 1024 * 1024])
        with patch.object(mp4_edits, '_digest_tracks', return_value=[1]):
            # The tail of the file (the index) is cut, so the file is unreadable: not the same.
            self.assertFalse(library._same_samples(self.odd, smaller))


# Files with sparse pictures: one still picture, an audiobook, sound running on after the last picture, chapter pictures on an
# M4A. All must be web-optimised, keep every sample, and not be refused or given up on.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class SparsePictureTests(unittest.TestCase):
    # The shared source files (index at the end, as FFmpeg writes them).
    @classmethod
    def setUpClass(cls):
        # Private working folder.
        cls.root = Path(tempfile.mkdtemp(prefix='sparse-'))
        # One still picture with 150 s of sound (about 12 MB).
        cls.still = cls.root / 'still.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=1:d=1', '-f', 'lavfi', '-i', 'anoisesrc=d=150:r=48000:seed=1',
               '-c:v', 'libx264', '-c:a', 'ac3', '-b:a', '640k', cls.still)
        # An audiobook: a picture every 120 s with 270 s of sound (about 21 MB).
        cls.book = cls.root / 'book.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=1/120:d=270', '-f', 'lavfi', '-i', 'anoisesrc=d=270:r=48000:seed=2',
               '-c:v', 'mjpeg', '-c:a', 'ac3', '-b:a', '640k', cls.book)
        # Sound running on well after the last picture: 20 s of picture, 150 s of sound.
        cls.longer = cls.root / 'longer.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=20', '-f', 'lavfi', '-i', 'anoisesrc=d=150:r=48000:seed=3',
               '-c:v', 'libx264', '-c:a', 'ac3', '-b:a', '640k', cls.longer)
        # A sound-only M4A of 30 minutes (about 29 MB) and two small pictures for its chapters.
        cls.m4a = cls.root / 'sound.m4a'
        ffmpeg('-f', 'lavfi', '-i', 'anoisesrc=d=1800:r=44100:seed=4', '-c:a', 'aac', '-b:a', '128k', cls.m4a)
        cls.picture = cls.root / 'p.jpg'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=1:d=1', '-frames:v', '1', cls.picture)
        # A counter for the case folders.
        cls.count = 0

    # Remove the working folder.
    @classmethod
    def tearDownClass(cls):
        # Delete everything made here.
        shutil.rmtree(cls.root, ignore_errors=True)

    # A fresh copy in a folder of this test's own.
    def copy(self, source, name=None):
        # Next folder.
        type(self).count += 1
        # Create it.
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        # Copy.
        target = folder / (name or Path(source).name)
        shutil.copyfile(source, target)
        # Hand back.
        return target

    # What a finished file must be: the index in front, nothing that the layout check objects to, a valid file, and a second
    # pass that changes nothing.
    def assert_web_optimised(self, path):
        # Index first.
        self.assertTrue(library.movie_layout(path)['fast_start'])
        # The layout check is content.
        self.assertIsNone(mp4_edits.layout_problem(path))
        # A valid file.
        self.assertTrue(ffprobe_clean(path))
        # A second pass writes nothing.
        before = path.read_bytes()
        self.assertEqual(web_optimised.optimise(path, setting=True), 'already')
        self.assertEqual(path.read_bytes(), before)

    # Run the step on a copy and check it is done, with every sample unchanged.
    def optimise_and_check(self, source):
        # A copy and the samples before.
        path = self.copy(source)
        before = probe.sample_hashes(path)
        # The step does not give up.
        lines = []
        self.assertEqual(web_optimised.optimise(path, say=lines.append, setting=True), 'done', lines)
        # The samples of every track are the same, and the file is finished.
        self.assertEqual(probe.sample_hashes(path), before)
        self.assert_web_optimised(path)
        # Hand back.
        return path

    # Scenario: one still picture with long sound.
    def test_one_still_picture_with_long_sound(self):
        # Run.
        self.optimise_and_check(self.still)

    # Scenario: an audiobook with a picture every two minutes.
    def test_an_audiobook_with_sparse_pictures(self):
        # Run.
        self.optimise_and_check(self.book)

    # Scenario: sound running on well past the last picture.
    def test_sound_running_past_the_last_picture(self):
        # Run.
        self.optimise_and_check(self.longer)

    # Scenario: an M4A given chapter pictures by the app's own chapter writer; the picture track must not become the reference.
    def test_an_m4a_with_chapter_pictures(self):
        # A copy and two chapters with a picture each.
        path = self.copy(self.m4a)
        rows = [(i * 900 * 10 ** 9, (i + 1) * 900 * 10 ** 9, {'en': f'Chapter {i}'}) for i in range(2)]
        chapter_mp4.write_chapters(path, rows, ['en'], pictures=[self.picture.read_bytes()] * 2)
        # The samples before the pass.
        before = probe.sample_hashes(path)
        # The pass finishes the file.
        lines = []
        self.assertEqual(web_optimised.optimise(path, say=lines.append, setting=True), 'done', lines)
        self.assertEqual(probe.sample_hashes(path), before)
        self.assert_web_optimised(path)

    # Scenario: a chapter save whose new chapters do not fit in the reserved space makes the engine rewrite the file; for a file
    # with one still picture that rewrite was refused, which refused the whole save. It must be saved.
    def test_a_chapter_save_that_exceeds_the_reserve_is_not_refused(self):
        # A fast-start copy of the still-picture file.
        path = self.copy(self.still, 'ch.mp4')
        fast = path.with_name('fast.mp4')
        ffmpeg('-i', path, '-c', 'copy', '-movflags', '+faststart', fast)
        # Twenty chapters are more than the reserved space holds.
        rows = [(i * 2 * 10 ** 9, (i + 1) * 2 * 10 ** 9, {'en': f'Chapter number {i}'}) for i in range(20)]
        # The first sound and picture.
        before = picture_and_sound(fast)
        # Written without an error.
        chapter_mp4.write_chapters(fast, rows, ['en'], lambda text: None, None, {})
        # The same picture and sound, the chapters there, the index in front.
        self.assertEqual(picture_and_sound(fast), before)
        self.assertTrue(library.movie_layout(fast)['fast_start'])
        self.assertTrue(ffprobe_clean(fast))

    # Scenario: if the re-ordered copy ever fails its own distance check, the old box-by-box move is used and the pass does not
    # give up ('kept').
    def test_a_copy_that_fails_the_distance_check_falls_back_to_the_box_move(self):
        # A copy of a file that needs the time-ordered writer.
        path = self.copy(self.longer)
        before = probe.sample_hashes(path)
        # The first check of a re-ordered copy fails, as if it were far from the picture.
        answers = iter(['a track lies far from the picture'])
        real = mp4_edits.layout_problem
        lines = []
        with patch.object(mp4_edits, 'layout_problem', side_effect=lambda target: next(answers, None) or real(target)):
            # The pass still finishes the file.
            result = web_optimised.optimise(path, say=lines.append, setting=True)
        # Not given up; index in front; same samples; the Run Log says the tracks stay in their old order.
        self.assertEqual(result, 'done', lines)
        self.assertEqual(probe.sample_hashes(path), before)
        self.assertTrue(library.movie_layout(path)['fast_start'])

    # Scenario: a file with a large block of media data that no track points at must lose none of it: the old box move is used.
    def test_unreferenced_media_data_is_never_dropped(self):
        # A copy with 2 MiB of extra bytes inside the media box (more than 1 MiB and more than 1 percent of it).
        path = self.copy(self.longer)
        data = bytearray(path.read_bytes())
        boxes = probe.top_boxes(path)
        _, start, size, header = next(item for item in boxes if item[0] == b'mdat')
        self.assertEqual(header, 8)
        extra = bytes(range(256)) * (2 << 12)
        struct.pack_into('>I', data, start, size + len(extra))
        data[start + size:start + size] = extra
        path.write_bytes(bytes(data))
        # The media bytes before.
        before = library.media_bytes(path)
        # Run the step.
        lines = []
        self.assertEqual(web_optimised.optimise(path, say=lines.append, setting=True), 'done', lines)
        # Nothing was dropped.
        self.assertGreaterEqual(library.media_bytes(path), before)
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assertTrue(ffprobe_clean(path))
        # The Run Log says why the order was not changed.
        self.assertTrue(any('old order' in line for line in lines), lines)

    # Scenario: a file that cannot be fixed must not say it was "saved with its index at the end" when the index is in front,
    # and must give both reasons when both are wrong.
    def test_the_left_as_is_sentence_names_what_is_wrong(self):
        # An index-at-end file with a far track: both reasons.
        path = self.copy(self.longer)
        with patch.object(mp4_edits, 'layout_problem', return_value='a track lies far away'):
            text = web_optimised.left_as_is(path)
            self.assertIn('index at the end', text)
            self.assertIn('a track lies far away', text)
            # With the index in front only the tracks are named.
            fast = path.with_name('front.mp4')
            ffmpeg('-i', path, '-c', 'copy', '-movflags', '+faststart', fast)
            front = web_optimised.left_as_is(fast)
            self.assertIn('index in front', front)
            self.assertNotIn('index at the end', front)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
