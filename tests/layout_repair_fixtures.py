# Shared small MP4 files for the "Fix streaming layout" tests (one file for each layout state).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: tests/test_layout_repair.py (the engine), tests/test_layout_worker.py (the worker commands) build their files
# here, so every test sees the same shapes: index at the end, index first with the subtitle data spread far from the picture,
# index first with the picture and data in playing order, fragmented. The clip is about 18 MB so that a block at the end of
# the file is far (over the 8 MiB limit) from the picture it belongs to.
"""Fixtures for the layout repair tests: made once for a test class, copied for each test."""
# shutil copies files and finds ffprobe.
import shutil
# tempfile makes private working folders.
import tempfile
# Path builds file paths.
from pathlib import Path
# patch switches a check off while a fixture is made.
from unittest.mock import patch

# The code under test and the helpers shared with the other layout tests.
import media_fixtures as media
import mp4_edits
from test_mp4_layout_interleave import add_tail_track

# Everything here needs FFmpeg, ffprobe and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# Make the shared files in a new private folder. Output: an object with root, clip (index at the end, fine otherwise), tail
# (index at the end and a subtitle block at the end), spread (index first, subtitle block far away), fine (index first, time
# order, no reserve), fragmented (movie fragments).
class Files:
    """The five kinds of file the layout tests need, built once."""

    # Build everything.
    def __init__(self):
        # Private working folder.
        self.root = Path(tempfile.mkdtemp(prefix='layout-repair-'))
        # 24 s of picture at 6 Mbit/s with stereo AAC; the index is at the end (no +faststart).
        self.clip = self.root / 'clip.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=24',
                  '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=3:d=24', '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
                  '-b:v', '6M', '-maxrate', '6M', '-bufsize', '12M', '-g', '30', '-c:a', 'aac', '-b:a', '128k', '-ac', '2',
                  '-fflags', '+bitexact', self.clip)
        # A donor with a mov_text track.
        srt = self.root / 'donor.srt'
        srt.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n\n', encoding='utf-8')
        donor = self.root / 'donor.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', srt, '-c:s', 'mov_text', donor)
        # The clip plus a small track stored in a block at the very end.
        self.tail = add_tail_track(self.clip, donor, self.root / 'tail.mp4', 24)
        # The old result: index first, the block still far from the picture (the old box-by-box move).
        self.spread = self.root / 'spread.mp4'
        with patch.object(mp4_edits, '_layout_problem', return_value=None):
            mp4_edits.make_fast_start(self.tail, self.spread, mp4_edits.RESERVE_VIDEO)
        # Index first and in playing order, with no spare room after the index.
        self.fine = self.root / 'fine.mp4'
        mp4_edits.make_fast_start(self.tail, self.fine, 0)
        # A fragmented file.
        self.fragmented = self.root / 'fragmented.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip, '-c', 'copy', '-movflags',
                  'frag_keyframe+empty_moov', self.fragmented)

    # A fresh copy of one of the files in a folder of its own (so a test may change it). Input: the file and an optional name.
    def copy(self, source, name=None):
        # A folder that does not clash between tests.
        folder = Path(tempfile.mkdtemp(dir=self.root))
        # The copy keeps the name unless another is asked for.
        target = folder / (name or Path(source).name)
        # Copy the bytes.
        shutil.copyfile(source, target)
        # Hand it back.
        return target

    # Remove everything made here.
    def close(self):
        # Delete the working folder.
        shutil.rmtree(self.root, ignore_errors=True)
