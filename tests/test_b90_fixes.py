# Build 90 review fixes: the first sample description keeps the first picture shape (problem 1) and sing-along beside other subtitles (problem 2).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files; nothing from a real broadcast is used."""
# Path builds file paths.
from pathlib import Path
# shutil.which finds the tools on PATH.
import shutil
# struct unpacks the pixel-shape numbers.
import struct
# sys.path is extended so src/ and tests/ modules import.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest

# Make src/ importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make tests/ importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# broadcast_fixtures makes broadcast-style test streams.
import broadcast_fixtures as fixtures
# library_metadata reads MP4 boxes.
import library_metadata as library
# picture_shapes is the module under test.
import picture_shapes
# remux_helper is the worker.
import remux_helper as worker
# video_table and packet helpers shared with the picture-shape tests.
from test_picture_shapes import video_table

# unittest.mock.patch.dict sets the worker's loss-approval answer for the length of a test.
from unittest.mock import patch

# Truthy only when ffmpeg and ffprobe exist.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


# Runs one conversion job the way the app does, with the run log and failure reports kept out of the way.
# Inputs: source and destination paths, extra job settings. Output: the list of failure messages (empty on success).
def run_job(source, destination, **extra):
    # Failure messages the worker reported.
    said = []
    # The job: subtitles on, no sound changes, no titles.
    job = dict({'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False,
                'audio_changes': {}, 'titles': False}, **extra)
    # Keep the run log out of the way and collect failures instead of printing them.
    with patch.object(worker, 'start_run_log', return_value=(Path(destination).with_suffix('.log'), None)), \
         patch.object(worker, 'close_run_log'), \
         patch.object(worker, 'report_failure', lambda stage, error: said.append(f'{stage}: {error}')):
        # A failed job ends with SystemExit; the failure text is in `said`.
        try:
            worker.run_native_job(job)
        except SystemExit:
            pass
    # Return what was reported.
    return said


# Reads the pixel shape (two numbers) from each sample description of a file's first video track.
# Input: a path. Output: a list of (horizontal, vertical) pairs, one per description.
def pasp_pairs(path):
    # The entries are the fourth item of the table.
    entries = video_table(path)[3]
    # Find each description's pasp box and unpack its two 32-bit numbers.
    return [struct.unpack('>II', dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:]))[b'pasp'][:8])
            for _, payload in entries]


# Protects the first sample description: it must carry the FIRST run's pixel shape whatever the temporary file declared.
class FirstDescriptionTests(unittest.TestCase):
    # entry_shape reads size and pixel shape; a missing box counts as square pixels.
    def test_entry_shape_reads_size_and_pixel_shape(self):
        # A 78-byte head with width 720 and height 576 at bytes 24 to 28, then a pasp box of 16:15.
        head = bytearray(78)
        head[24:28] = struct.pack('>HH', 720, 576)
        boxes = library.encode_boxes([(b'pasp', struct.pack('>II', 16, 15))])
        # With the box.
        self.assertEqual(picture_shapes.entry_shape((b'mp4v', bytes(head) + boxes)),
                         (720, 576, picture_shapes.Fraction(16, 15)))
        # Without the box.
        self.assertEqual(picture_shapes.entry_shape((b'mp4v', bytes(head))), (720, 576, picture_shapes.Fraction(1)))

    # An MKV that states the 16:9 shape (the second run), sent to MP4 and MOV, must still open with the 4:3 description.
    @unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
    def test_a_stated_shape_that_is_not_the_first_does_not_change_the_first_description(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            # 4:3, 16:9, 4:3 stream.
            fixtures.make_continuous(folder / 'in.ts')
            # An MKV that declares the second shape (16:9) for the whole track.
            mkv = folder / 'stated.mkv'
            self.assertEqual(run_job(folder / 'in.ts', mkv, pictureShape='choose:2'), [])
            for extension in ('.mp4', '.mov'):
                with self.subTest(extension=extension):
                    out = folder / f'out{extension}'
                    # An MKV source goes through the full workflow, like the app's job.
                    self.assertEqual(run_job(mkv, out), [])
                    # First (4:3) is 16:15 and second (16:9) is 64:45; before the fix both were 64:45.
                    self.assertEqual(pasp_pairs(out), [(16, 15), (64, 45)])


# Builds one packet dict like the ones pgs_packet_info returns. Input: time, length, and the bytes (hashed like ffprobe does). Output: a dict.
def packet(time, length, data):
    # ffprobe writes the hash as 'SHA256:<hex>'.
    import hashlib
    return {'pts_time': time, 'duration_time': length, 'data_hash': 'SHA256:' + hashlib.sha256(data).hexdigest()}


# Protects the sing-along check: FFmpeg's empty end markers are allowed, and nothing else is.
class SingAlongSamplesTests(unittest.TestCase):
    # The file's own samples used by the tests below: two lines, the second starting the moment the first ends.
    source = [packet('0.000000', '1.000000', b'line one'), packet('1.000000', '1.000000', b'line two')]

    # The written track equals the file: kept.
    def test_identical_samples_are_kept(self):
        self.assertTrue(worker.singalong_samples_kept(self.source, list(self.source)))

    # An empty sample FFmpeg adds just before a line that starts at the same time is allowed (this is the real case).
    def test_an_empty_end_marker_before_a_line_at_the_same_time_is_allowed(self):
        marker = packet('1.000000', 'N/A', bytes(2))
        self.assertTrue(worker.singalong_samples_kept(self.source, [self.source[0], marker, self.source[1]]))

    # A changed colour byte (different data) is refused.
    def test_a_changed_sample_is_refused(self):
        changed = [self.source[0], packet('1.000000', '1.000000', b'line twp')]
        self.assertFalse(worker.singalong_samples_kept(self.source, changed))

    # A changed time is refused.
    def test_a_moved_sample_is_refused(self):
        moved = [self.source[0], packet('1.040000', '1.000000', b'line two')]
        self.assertFalse(worker.singalong_samples_kept(self.source, moved))

    # A missing sample, at the end or in the middle, is refused.
    def test_a_missing_sample_is_refused(self):
        self.assertFalse(worker.singalong_samples_kept(self.source, self.source[:1]))
        self.assertFalse(worker.singalong_samples_kept(self.source, self.source[1:]))

    # An empty sample that is NOT at the same time as the next sample (or ends the list) is refused.
    def test_an_empty_sample_elsewhere_is_refused(self):
        stray = packet('0.500000', 'N/A', bytes(2))
        self.assertFalse(worker.singalong_samples_kept(self.source, [self.source[0], stray, self.source[1]]))
        tail = packet('2.000000', 'N/A', bytes(2))
        self.assertFalse(worker.singalong_samples_kept(self.source, list(self.source) + [tail]))

    # A file with no samples at all is not accepted as kept only when the output has extra content.
    def test_extra_real_sample_is_refused(self):
        extra = list(self.source) + [packet('2.000000', '1.000000', b'line three')]
        self.assertFalse(worker.singalong_samples_kept(self.source, extra))
