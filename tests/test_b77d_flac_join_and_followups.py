# Build 77 package D tests: a join of cut FLAC clips (#324), the kept .tail file (#440 C26) and the block digest (#440 C29).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: (1) a join of two cut FLAC clips must state its own length and a not-known checksum, in each container; (2) when the
# in-place rewrite in recording_details.restore fails AFTER it has started, the hidden .tail file (the only intact copy of the
# data behind the movie index) must be kept; (3) trim_attachments.digest gives the known SHA-256 answers and reads in blocks.

"""Tests for #324 joins of cut FLAC clips and the two #440 follow-ups."""
# hashlib gives the reference digest.
import hashlib
# io captures printed progress.
import io
# sys extends the import path.
import sys
# tempfile gives throw-away folders.
import tempfile
# unittest is the standard test framework.
import unittest
# Path gives object-style paths.
from pathlib import Path
# patch temporarily replaces functions.
from unittest.mock import patch

# Put src/ and tests/ first so the repository's modules import without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import flac_streaminfo
import media_fixtures as media
import recording_details as details
import remux_helper as worker
import test_recording_details as base
import trim_attachments

# True when FFmpeg with x264 and MKVToolNix are present; the media test is skipped otherwise.
READY = bool(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'))


# Class: a join of two cut FLAC clips. A failure means a joined file shows the wrong length or a stale checksum.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class JoinOfCutFlacClips(unittest.TestCase):
    # Scenario (MP4: the join is refused and nothing is saved, as designed): two 4 s FLAC clips, each cut (1 s to 3 s, then 0.5 s to 2.5 s), joined into one file per container. Expects the
    # saved file to state exactly the samples it decodes to (about 4 s in all), no checksum (16 zero bytes), and a clean decode.
    def test_join_of_cut_flac_clips_states_its_own_length_and_no_checksum(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            # media.SOUND is shared fixture state; add FLAC only if missing (as test_remux_trim does).
            media.SOUND.setdefault('flac', ('-c:a', 'flac'))
            for extension in ('mkv', 'mp4'):
                with self.subTest(extension):
                    # One clip and a byte-for-byte copy of it: a join refuses clips whose FLAC setup data (which includes the
                    # whole-sound checksum) differs, so two different clips would never reach the cut-and-correct step.
                    first = media.make_clip(folder / f'{extension}0.{extension}', media.H264, 0, codec='flac')
                    second = folder / f'{extension}1.{extension}'
                    second.write_bytes(first.read_bytes())
                    clips = [first, second]
                    out = folder / f'joined.{extension}'
                    job = {'sources': [str(c) for c in clips], 'destination': str(out),
                           'trims': [{'start': '1', 'end': '3'}, {'start': '0.5', 'end': '2.5'}]}
                    # Run the join with its log and output out of the way; a SystemExit is a failure.
                    with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                            patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                        try:
                            worker.run_join_job(job)
                        except SystemExit:
                            # By design (check_join_sound) a join of FLAC sound into MP4 is refused with 'Nothing was saved',
                            # because the app cannot yet line FLAC up there (the reason goes to the log and stderr, not stdout); no file may exist.
                            if extension == 'mp4' and not out.exists():
                                continue
                            self.fail(printed.getvalue()[-3000:])
                    # MP4 must have been refused above, never saved.
                    self.assertEqual(extension, 'mkv', 'a FLAC join into MP4 was expected to be refused')
                    # The stated description of the sound track (stream 1).
                    info = flac_streaminfo.streaminfo(media.FFMPEG, out, 1)
                    self.assertIsNotNone(info)
                    stated = flac_streaminfo.total_samples(info)
                    counted = flac_streaminfo.counted_samples(media.FFMPEG, out, 1, 1)
                    # The stated length is the real length, and is far shorter than the 8 s of the two sources.
                    self.assertEqual(stated, counted)
                    self.assertLess(stated, 6 * 48000)
                    # Checksum marked not known.
                    self.assertEqual(info[18:34], bytes(16))
                    # Whole file decodes without error.
                    media.run(media.FFMPEG, '-v', 'error', '-i', out, '-f', 'null', '-')
                    # Running the correction again finds nothing left to change.
                    self.assertEqual(flac_streaminfo.correct(media.FFMPEG, media.shutil.which('ffprobe'), out), [])


# Class: C26 follow-up. Once the rewrite of the output has started, the .tail file is the only intact copy of the data behind
# the movie index, so a failure then must leave it in place.
class TailFileKeptWhenRewriteFails(unittest.TestCase):
    # Scenario: copying to .tail works, then writing the new movie box into the output fails. Expects the error to reach the
    # caller and exactly one .tail file, holding the data that followed the old movie box, to remain.
    def test_tail_file_kept_when_the_rewrite_fails(self):
        with tempfile.TemporaryDirectory() as name:
            source, output = Path(name, 'a.mov'), Path(name, 'b.mov')
            source.write_bytes(base.movie(1000, 0, base.keyed(b'com.apple.quicktime.model', b'Phone')))
            output.write_bytes(base.movie(5000, 0, index_first=True))
            real_open = Path.open

            # Wrapper for the output's read/write handle whose writes fail like a dying disk.
            class Failing:
                def __init__(self, inner):
                    self.inner = inner
                def __enter__(self):
                    return self
                def __exit__(self, *error):
                    self.inner.close()
                def __getattr__(self, attribute):
                    return getattr(self.inner, attribute)
                def write(self, data):
                    raise OSError('No space left on device')

            # Only the output opened 'r+b' is made to fail; the .tail file is written normally.
            def fake_open(path, mode='r', *args, **options):
                handle = real_open(path, mode, *args, **options)
                return Failing(handle) if path.name == 'b.mov' and mode == 'r+b' else handle

            with patch.object(Path, 'open', fake_open):
                with self.assertRaises(OSError):
                    details.restore(source, output)
            tails = [item for item in Path(name).iterdir() if item.name.endswith('.tail')]
            self.assertEqual(len(tails), 1)
            # It holds the media data that followed the old movie box: not empty.
            self.assertGreater(tails[0].stat().st_size, 0)


# Class: C29 follow-up. The digest must equal the known SHA-256 answers and must read in blocks, not the whole file at once.
class BlockDigest(unittest.TestCase):
    # Scenario: known answers for empty input and for a 2 MiB + 3 byte file of a repeating pattern (the second compared with
    # hashlib over the same bytes, built independently of the function under test), and the number of reads made.
    def test_known_digests_and_reads_in_blocks(self):
        with tempfile.TemporaryDirectory() as name:
            empty = Path(name, 'e')
            empty.write_bytes(b'')
            # The published SHA-256 of nothing.
            self.assertEqual(trim_attachments.digest(empty), 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')
            big = Path(name, 'big')
            data = bytes(range(256)) * ((2 << 20) // 256) + b'abc'
            big.write_bytes(data)
            self.assertEqual(trim_attachments.digest(big), hashlib.sha256(data).hexdigest())
            # Count the sizes asked for by read(): none may exceed one 1 MiB block, and there must be several.
            sizes = []
            real_open = Path.open

            class Counting:
                def __init__(self, inner):
                    self.inner = inner
                def __enter__(self):
                    return self
                def __exit__(self, *error):
                    self.inner.close()
                def read(self, size=-1):
                    sizes.append(size)
                    return self.inner.read(size)

            with patch.object(Path, 'open', lambda path, mode='r', *a, **k: Counting(real_open(path, mode, *a, **k))):
                trim_attachments.digest(big)
            self.assertGreaterEqual(len(sizes), 3)
            self.assertTrue(all(0 < size <= 1 << 20 for size in sizes), sizes)


if __name__ == '__main__':
    unittest.main()
