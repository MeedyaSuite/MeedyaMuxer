# Tests of the time-ordered layout of web-optimised MP4 files (D-594, refining D-116 and D-122).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: a player that streams a file reads it from front to back. When the data of a subtitle, caption or chapter
# track sits in a block at the very end of the file, far from the picture, the player jumps there and back at nearly every
# line and stalls. These tests build small synthetic files with that fault (an owner's Plex log showed a small track of
# 96-byte samples in the last megabytes of an 862 MB file) and check that the web-optimised step stores the samples of every
# track in the order they play, changes no sample, and does nothing the second time. tests/mp4_layout_probe.py reads the
# boxes independently of the engine code under test.
"""Time-ordered web-optimised layout: no track's data in a separate block, same samples, same result when repeated."""
# hashlib hashes whole files to prove a second pass changes nothing.
import hashlib
# os sets the web-optimised setting for the job.
import os
# shutil finds ffprobe and copies files.
import shutil
# struct builds the boxes of the hand-made track.
import struct
# subprocess runs ffprobe.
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
import chapter_saving as saving  # noqa: E402
import chapters  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import mp4_layout_probe as probe  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402

# The most a track's data may lie from the picture playing at the same time, in the checks below: 4 MiB and 2 seconds.
MAX_GAP_BYTES = 4 << 20
MAX_GAP_SECONDS = 2.0
# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')
# Size of each sample of the hand-made track, as in the owner's log.
SAMPLE_BYTES = 96


# The boxes inside a payload held in memory, as a list of (kind, payload).
def children(data):
    """[(kind, payload)] for the boxes packed in data."""
    # The result and the cursor.
    found, cursor = [], 0
    # While a header fits.
    while cursor + 8 <= len(data):
        # Size and name.
        size, kind = struct.unpack_from('>I4s', data, cursor)
        # Keep the payload.
        found.append((kind, data[cursor + 8:cursor + size]))
        # Next box.
        cursor += size
    # All boxes.
    return found


# Pack (kind, payload) pairs into bytes.
def pack(items):
    """The boxes for the (kind, payload) pairs."""
    # Each box is a 4-byte size, the name and the payload.
    return b''.join(struct.pack('>I4s', len(value) + 8, kind) + value for kind, value in items)


# Copy of a clip with an extra track of constant-size samples stored in a block of its own after everything else, as in the
# owner's Plex log. The clip must be an ordinary FFmpeg file with its index last. Inputs: the clip, a donor file with a
# mov_text track (its sample description is reused), the output path and the sample count (one per second).
def add_tail_track(clip, donor, path, count):
    """Write path: clip plus a small constant-size-sample track whose samples are one block at the very end."""
    # Top-level boxes of the clip as (kind, start, size, header).
    boxes = probe.top_boxes(clip)
    # The bytes of the clip.
    data = Path(clip).read_bytes()
    # The index must be the last box so earlier offsets stay valid.
    assert boxes[-1][0] == b'moov'
    # The index payload of the clip and the donor's text track.
    movie = children(data[boxes[-1][1] + 8:boxes[-1][1] + boxes[-1][2]])
    donor_bytes = Path(donor).read_bytes()
    donor_boxes = probe.top_boxes(donor)
    donor_movie = children(next(donor_bytes[start + 8:start + size] for kind, start, size, _ in donor_boxes
                                if kind == b'moov'))
    donor_trak = next(value for kind, value in donor_movie if kind == b'trak')

    # Rebuild a container, replacing the boxes named in 'new' (recursing through the sample table's parents).
    def rebuild(payload, new):
        # Each child.
        items = []
        # Visit.
        for kind, value in children(payload):
            # Parents on the way down.
            if kind in {b'mdia', b'minf', b'stbl'}:
                # Recurse.
                value = rebuild(value, new)
            # A replaced box.
            elif kind in new:
                # New payload.
                value = new[kind]
            # Keep.
            items.append((kind, value))
        # Packed again.
        return pack(items)

    # The donor's timescale (one second is this many ticks).
    mdhd = dict(children(dict(children(donor_trak))[b'mdia']))[b'mdhd']
    scale = struct.unpack_from('>I', mdhd, 20 if mdhd[0] else 12)[0]
    # The samples: a 2-byte length and text, 96 bytes in all.
    sample = struct.pack('>H', SAMPLE_BYTES - 2) + b'x' * (SAMPLE_BYTES - 2)

    # The new track with its first chunk at 'offset': all samples in one chunk, constant size, one per second.
    def track(offset):
        # Sample tables.
        new = {b'stts': struct.pack('>IIII', 0, 1, count, scale), b'stsc': struct.pack('>IIIII', 0, 1, 1, count, 1),
               # Constant size: version/flags, the size, the count.
               b'stsz': struct.pack('>III', 0, SAMPLE_BYTES, count), b'stco': struct.pack('>III', 0, 1, offset)}
        # The track header gets its own number.
        items = []
        # Visit the donor track's boxes.
        for kind, value in children(donor_trak):
            # Track id (version 0 payload: id at byte 12).
            if kind == b'tkhd':
                # Patch.
                value = value[:12] + struct.pack('>I', 50) + value[16:]
            # The media box holds the tables.
            if kind == b'mdia':
                # Replace.
                value = rebuild(value, new)
            # The edit list and track references of the donor would not fit.
            if kind in {b'edts', b'tref'}:
                # Left out.
                continue
            # Keep.
            items.append((kind, value))
        # Packed.
        return pack([(b'trak', pack(items))])

    # Size of the index with the new track (the offset's width does not change the size).
    new_items = [(kind, value) for kind, value in movie]
    # The movie header's next track number.
    new_items = [(kind, value[:96] + struct.pack('>I', 51) + value[100:] if kind == b'mvhd' and value[0] == 0 else value)
                 for kind, value in new_items]
    # The index with a placeholder offset.
    moov = pack([(b'moov', pack(new_items) + track(0))])
    # Everything before the old index.
    front = data[:boxes[-1][1]]
    # The new media box comes right after the new index.
    offset = len(front) + len(moov) + 8
    # The final index.
    moov = pack([(b'moov', pack(new_items) + track(offset))])
    # Write: old boxes, the index, then the media box with all the samples.
    Path(path).write_bytes(front + moov + struct.pack('>I4s', 8 + SAMPLE_BYTES * count, b'mdat') + sample * count)
    # Done.
    return path


# The digests of the picture and the sound only (the first video and the first audio track), as {handler: digest}.
def picture_and_sound(path):
    """{'vide': digest, 'soun': digest} for the first track of each kind."""
    # Tracks and digests in the same order.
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
    result = subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-i', str(path)], capture_output=True, text=True)
    # Nothing on either channel.
    return not result.stderr.strip() and result.returncode == 0


# The MD5-style digest of a whole file.
def file_digest(path):
    """SHA-256 of the file's bytes."""
    # Read in blocks.
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        # Block by block.
        for block in iter(lambda: file.read(1 << 20), b''):
            # Feed.
            digest.update(block)
    # Hex text.
    return digest.hexdigest()


# Protects the time-ordered layout: whatever put a track's data at the end of the file, the web-optimised step must bring it
# next to the picture it belongs to, change no sample, keep the file valid and do nothing a second time. A failure means
# players that stream the file jump around it (Plex buffering).
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class TimeOrderedLayoutTests(unittest.TestCase):
    # One shared video clip (about 18 MB so that a block at the end is far from the picture) and the donor text track.
    @classmethod
    def setUpClass(cls):
        # Private working folder.
        cls.root = Path(tempfile.mkdtemp(prefix='interleave-'))
        # 24 s of 640x360 picture at 6 Mbit/s with stereo AAC and two chapters; the index is at the end (no +faststart).
        meta = cls.root / 'chapters.ffmeta'
        meta.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=12000\ntitle=One\n'
                        '[CHAPTER]\nTIMEBASE=1/1000\nSTART=12000\nEND=24000\ntitle=Two\n', encoding='utf-8')
        cls.clip = cls.root / 'clip.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=24',
                  '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=3:d=24', '-i', meta, '-map', '0:v', '-map', '1:a',
                  '-map_chapters', '2', '-c:v', 'libx264', '-b:v', '6M', '-maxrate', '6M', '-bufsize', '12M', '-g', '30',
                  '-c:a', 'aac', '-b:a', '128k', '-ac', '2', '-fflags', '+bitexact', cls.clip)
        # A donor with a mov_text track.
        srt = cls.root / 'donor.srt'
        srt.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n\n', encoding='utf-8')
        cls.donor = cls.root / 'donor.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', srt, '-c:s', 'mov_text', cls.donor)
        # The clip with a small constant-size track at the very end.
        cls.tail = add_tail_track(cls.clip, cls.donor, cls.root / 'tail.mp4', 24)
        # What plain FFmpeg gives for the picture and the sound (the samples must equal these).
        cls.plain = cls.root / 'plain.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.clip, '-map', '0:v', '-map', '0:a',
                  '-map_chapters', '-1', '-c', 'copy', '-fflags', '+bitexact', cls.plain)

    # Remove the working folder.
    @classmethod
    def tearDownClass(cls):
        # Delete everything made here.
        shutil.rmtree(cls.root, ignore_errors=True)

    # A fresh copy of a file in a folder of this test's own.
    def copy(self, source, name=None):
        # A folder that does not clash between tests.
        folder = Path(tempfile.mkdtemp(dir=self.root))
        # Copy.
        target = folder / (name or Path(source).name)
        shutil.copyfile(source, target)
        # Hand back.
        return target

    # Assert every track of the file lies close to the picture of the same time.
    def assert_time_ordered(self, path):
        # The measure of tests/mp4_layout_probe.py.
        for number, (gap, seconds) in probe.separation(path).items():
            # Bytes.
            self.assertLessEqual(gap, MAX_GAP_BYTES, f'track {number} lies {gap} bytes from the picture')
            # Media time.
            self.assertLessEqual(seconds, MAX_GAP_SECONDS, f'track {number} lies {seconds} s from the picture')

    # Scenario: the owner's shape. A track of 96-byte samples sits as one block after all the picture data (here also with
    # the index at the end). The fixture itself must show the fault, then the step must fix it.
    def test_a_small_constant_size_track_in_a_block_at_the_end_is_brought_next_to_the_picture(self):
        # Copy of the faulty file.
        path = self.copy(self.tail)
        # The fault is there: the track's data is far from the picture, after all of it.
        gap = probe.separation(path)
        self.assertGreater(max(item[0] for item in gap.values()), MAX_GAP_BYTES)
        # The samples as they are now.
        before = probe.sample_hashes(path)
        # Run the step.
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # Index first.
        self.assertEqual(probe.top_kinds(path)[:2], ['ftyp', 'moov'])
        # Close to the picture.
        self.assert_time_ordered(path)
        # No track has all its data after the last picture data.
        tracks = probe.read_tracks(path)
        last_picture = max(item[0] for item in tracks[0]['chunks'])
        self.assertLess(min(item[0] for item in tracks[-1]['chunks']), last_picture)
        # Every track's samples are unchanged.
        self.assertEqual(probe.sample_hashes(path), before)
        # Picture and sound equal what plain FFmpeg writes.
        self.assertEqual(picture_and_sound(path), picture_and_sound(self.plain))
        # A valid file.
        self.assertTrue(ffprobe_clean(path))
        # The same step again changes nothing.
        digest = file_digest(path)
        self.assertEqual(web_optimised.optimise(path, setting=True), 'already')
        self.assertEqual(file_digest(path), digest)

    # Scenario: a file that already has its index in front (what the old step produced) but its track at the end is not "already
    # done": the step must rewrite it.
    def test_an_old_web_optimised_file_with_a_block_at_the_end_is_fixed(self):
        # Copy of the faulty file.
        path = self.copy(self.tail)
        # Make the old result: index in front, the block still at the end (the old box-by-box move).
        with patch.object(mp4_edits, '_layout_problem', return_value=None):
            # Move the index only.
            moved = path.with_name('moved.mp4')
            self.assertTrue(mp4_edits.make_fast_start(path, moved, mp4_edits.RESERVE_VIDEO))
        # Index in front, block still far away.
        self.assertEqual(probe.top_kinds(moved)[:2], ['ftyp', 'moov'])
        self.assertGreater(max(item[0] for item in probe.separation(moved).values()), MAX_GAP_BYTES)
        # Not "already done" any more.
        self.assertFalse(mp4_edits.already_web_optimised(moved, mp4_edits.RESERVE_VIDEO))
        # The step fixes it.
        self.assertEqual(web_optimised.optimise(moved, setting=True), 'done')
        # Close to the picture and the same samples.
        self.assert_time_ordered(moved)
        self.assertEqual(probe.sample_hashes(moved), probe.sample_hashes(self.tail))
        # And now it is done.
        self.assertTrue(mp4_edits.already_web_optimised(moved, mp4_edits.RESERVE_VIDEO))

    # Scenario: the whole job with a text subtitle track that has a top-placed cue, which makes the engine rewrite the track at
    # the end of the file (position_timed_text). The finished file must be time-ordered.
    def test_a_job_with_a_positioned_subtitle_ends_time_ordered(self):
        # The subtitle: 22 one-second cues, odd ones placed at the top.
        srt = self.root / 'lines.srt'
        srt.write_text(''.join(f'{n}\n00:00:{n:02},000 --> 00:00:{n:02},800\n' + ('{\\an8}' if n % 2 else '') + f'Line {n}\n\n'
                               for n in range(1, 23)), encoding='utf-8')
        # The source: picture, sound and the subtitle in Matroska.
        folder = Path(tempfile.mkdtemp(dir=self.root))
        source = folder / 'source.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-i', srt, '-map', '0:v', '-map', '0:a',
                  '-map', '1:s', '-c', 'copy', '-c:s', 'srt', source)
        # The job, with the web-optimised setting on and the placement kept (a sidecar is accepted for the placed track).
        output = folder / 'out.mp4'
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}):
            # Run it.
            self.assertIsNotNone(worker.remux(source, output, lambda _: None, confirm_text_sidecars=lambda entries: True,
                                              confirm_standard_placement=lambda stream: False))
        # The text track is there, with the index first.
        self.assertIn('sbtl', [track['handler'] for track in probe.read_tracks(output)])
        self.assertEqual(probe.top_kinds(output)[:2], ['ftyp', 'moov'])
        # Time-ordered.
        self.assert_time_ordered(output)
        # Picture and sound are what plain FFmpeg writes.
        self.assertEqual(picture_and_sound(output), picture_and_sound(self.plain))
        # A valid file, and a second pass changes nothing.
        self.assertTrue(ffprobe_clean(output))
        digest = file_digest(output)
        self.assertEqual(web_optimised.optimise(output, setting=True), 'already')
        self.assertEqual(file_digest(output), digest)

    # Scenario: chapters saved into a file that is already web-optimised are appended at the end by the chapter writer; the
    # saved file must be time-ordered again, with the picture and sound unchanged.
    def test_chapters_saved_into_a_web_optimised_file_end_time_ordered(self):
        # A web-optimised copy of the clip (it has two chapters).
        path = self.copy(self.clip, 'chaptered.mp4')
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # The samples before the edit.
        before = picture_and_sound(path)
        # The editing function: one more chapter.
        def add(document):
            # The first edition's chapter list.
            held = document['editions'][0]['chapters']
            # Append one chapter named Added at 20 s.
            held.append(chapters.new_chapter(20_000_000_000, [{'name': 'Added', 'language': 'en'}]))
        # Save through the real chapter saver with the setting on.
        with patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': '1'}), patch.object(worker, 'progress'):
            # Run it.
            saving.Saver(path.parent).save(path, add)
        # Index first, time-ordered, the same picture and sound, a valid file, three chapters.
        self.assertEqual(probe.top_kinds(path)[:2], ['ftyp', 'moov'])
        self.assert_time_ordered(path)
        self.assertEqual(picture_and_sound(path), before)
        self.assertTrue(ffprobe_clean(path))
        self.assertEqual(len(saving.Saver(path.parent).read(path)[0]['editions'][0]['chapters']), 3)

    # Scenario: a file whose tables cannot be re-ordered by this step (data outside any media box) keeps the old move and is
    # not made worse: the step still gives a valid file or keeps the original.
    def test_a_failed_check_keeps_the_original_and_says_so(self):
        # Copy of the faulty file.
        path = self.copy(self.tail)
        # The bytes now.
        digest = file_digest(path)
        # Lines the step reports.
        lines = []
        # Make the check of the new file fail.
        with patch.object(mp4_edits, '_digest_tracks', side_effect=[[1], [2]]):
            # Run it.
            result = web_optimised.optimise(path, say=lines.append, setting=True)
        # The file was kept and the Run Log says so in words.
        self.assertEqual(result, 'kept')
        self.assertEqual(file_digest(path), digest)
        self.assertTrue(any('Not web-optimised' in line for line in lines), lines)
        # No temporary file is left.
        self.assertEqual([item.name for item in path.parent.iterdir()], [path.name])


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
