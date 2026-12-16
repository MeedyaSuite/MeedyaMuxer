# Check that a section cut from a TrueHD clip starts its sound on a major sync packet (run plan P14, #42).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""TrueHD resynchronises only at major sync packets, about every 16 packets. FFmpeg drops the packets before the
first one when it is given a stream that starts anywhere else, so a cut must start the sound on one itself.

The clips are generated here with FFmpeg's own TrueHD encoder and joined with MKVToolNix, in a temporary folder.
Nothing is played and no real recording is used.
"""
# Exact ratios for packet times, with no rounding error.
from fractions import Fraction
# io.StringIO captures the job's printed output.
import io
# Path builds file names.
from pathlib import Path
# Used only to extend sys.path.
import sys
# Makes the throwaway folder.
import tempfile
# The test framework.
import unittest
# patch temporarily replaces functions in the worker.
from unittest.mock import patch

# Make src importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the shared helpers importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Shared helpers that generate clips and measure sound.
import media_fixtures as media
# The remux worker under test.
import remux_helper as worker

# Teach the shared fixtures how to encode TrueHD (FFmpeg's encoder is marked experimental, so -strict -2 allows it); setdefault leaves an existing entry alone.
media.SOUND.setdefault('truehd', ('-c:a', 'truehd', '-strict', '-2'))
# The audio sample rate the fixtures use for H.264 clips (Hz).
RATE = media.KINDS[media.H264][1]
# Why this rate: it is the NTSC 29.97 fps rate, chosen so the keyframe falls between major syncs.
# 30000/1001 pictures a second, so that a keyframe (every 30 pictures, at 1.001 s) falls between major syncs.
# 29.97 pictures a second, written exactly.
PICTURES = Fraction(30000, 1001)


# Helper: builds a fake sound packet record. pts is the start time in seconds,
# key says whether it is a major sync packet. Duration is 1/1200 s (one TrueHD access unit at 48 kHz is 40 samples).
def packet(pts, key=False):
    # The record: exact start, fixed length, key flag, and a hash string made from the time so packets are distinguishable.
    return {'pts': Fraction(pts), 'duration': Fraction(1, 1200), 'key': key, 'hash': str(pts)}


# Protects: the cut-planning rules for TrueHD sound. TrueHD can only start decoding at a
# major sync packet, so a section that starts elsewhere must begin at the next one.
# A failure means cut sections start with silence or garbled sound. No FFmpeg is needed.
class MajorSyncPlanTests(unittest.TestCase):
    # Scenario: 200 fake packets with a major sync every 16th (0, 16, 32 ...). A cut starting at
    # 21/1200 s must begin at packet 32, the first sync at or after it, and run to the last (199).
    def test_a_cut_keeps_nothing_before_the_first_major_sync_packet(self):
        # 200 packets; those whose number divides by 16 are major syncs.
        track = [packet(Fraction(n, 1200), n % 16 == 0) for n in range(200)]
        # Plan the section: stream 1, start 21/1200 s, no end, the last argument says stream 1 is TrueHD-like and needs the sync rule.
        kept = worker.section_sound(track, 1, Fraction(21, 1200), None, (), (), False, False, {1})
        # The first kept packet is the sync at index 32, not 21.
        self.assertEqual(kept[0], 32)
        # Everything up to the end is kept.
        self.assertEqual(kept[-1], 199)
        # Control cases: without the TrueHD flag, or without a cut start, the rule must not apply.
        # Other sound is not touched, and a section that is not cut at its start keeps every packet.
        # Other sound codecs still start exactly at packet 21.
        self.assertEqual(worker.section_sound(track, 1, Fraction(21, 1200), None, (), (), False, False)[0], 21)
        # TrueHD with no cut start keeps from packet 0.
        self.assertEqual(worker.section_sound(track, 1, None, None, (), (), False, False, {1})[0], 0)

    # Scenario: none of the packets is a major sync. Nothing can be decoded, so nothing is kept,
    # instead of producing broken sound.
    def test_no_major_sync_packet_at_all_keeps_nothing(self):
        # Five non-key packets and candidate indexes 1 to 3 give an empty list.
        self.assertEqual(worker.from_major_sync([packet(n) for n in range(5)], [1, 2, 3]), [])


# Protects: real TrueHD clips cut and joined into MKV: each cut section's sound must start
# on a major sync packet near its first picture, and a join of three cut clips stays in step
# (no sound drift). A failure means lip-sync loss or silent starts in joins of TrueHD sound.
# Skipped without FFmpeg with TrueHD and x264, and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('truehd')
                     and media.has_encoder('libx264'), 'FFmpeg with TrueHD and x264, and MKVToolNix are needed')
# Test class: joins of TrueHD sound.
class TrueHdJoinTests(unittest.TestCase):
    @classmethod
    # Generates three short H.264 + TrueHD MKV clips once.
    def setUpClass(cls):
        # A self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)
        # Three clips, each with a different picture (n), TrueHD sound...
        cls.clips = [media.make_clip(cls.folder / f'truehd-{n}.mkv', media.H264, n, codec='truehd',
                                     # ...at 29.97 fps.
                                     picture_rate=PICTURES) for n in range(3)]

    # Scenario: cut the first clip from 1.001 s to 3.003 s, as a first and as a later section,
    # then read the staged packets. The sound's first packet must be a sync packet starting at or
    # after the first picture and less than about 16 packets (13.4 ms) later.
    def test_a_cut_section_starts_its_sound_on_a_major_sync_packet(self):
        # Use the first generated clip.
        clip = self.clips[0]
        # Probe it the way the join code does.
        movie = worker.join_probe(clip)
        # Try the section as the first of a join and as a later one.
        for first in (True, False):
            # Cut the clip from 1.001 s to 3.003 s into a staging file (second result ignored)...
            staged, _ = worker.trim_join_clip(clip, movie, Fraction(1001, 1000), Fraction(3003, 1000),
                                              # ...into its own folder, telling the cutter whether it is the first section.
                                              self.folder / f'section-{first}', first_section=first)
            # Read every packet of the cut file: part[0] is video, part[1] is sound.
            part = worker.read_clip_packets(staged)
            # Time of the earliest picture.
            picture = min(p['pts'] for p in part[0])
            # The first sound packet must be a major sync (key) packet.
            self.assertTrue(part[1][0]['key'])
            # Timing limits: the sound starts within 16 packets (13.4 ms) after the first picture, never before it.
            # The sound starts within 16 packets (13.4 ms) after the first picture, and not before it.
            # Sound does not start before the picture.
            self.assertGreaterEqual(part[1][0]['pts'], picture)
            # And not more than 16 packets plus 2 ms of tolerance late.
            self.assertLess(part[1][0]['pts'] - picture, Fraction(16, 1200) + Fraction(2, 1000))

    # Scenario: join three clips, each trimmed to 1.001-3.003 s, into one MKV. Streams must be
    # h264 and truehd, there must be 180 pictures (3 x 60), and the sound must line up with the
    # picture at every section's start within 1 ms, with matching content. A failure means
    # sound drifts or is damaged in joined TrueHD sections.
    def test_trimmed_truehd_sections_join_into_mkv_in_step(self):
        # Path of the joined result.
        output = self.folder / 'joined.mkv'
        # The join request: the three clips as text and the destination...
        job = {'sources': list(map(str, self.clips)), 'destination': str(output),
               # ...and the same trim, 1.001 s to 3.003 s, for each (list repeated three times).
               'trims': [{'start': '1.001', 'end': '3.003'}] * 3}
        # Redirect the run log into the temp folder, skip closing it and capture printed output
        # (one with-statement continued over two lines; no comment can sit between them).
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            # The join reports failure by exiting.
            try:
                # Run the real join.
                worker.run_join_job(job)
            # A SystemExit means the job failed.
            except SystemExit:
                # Fail with the last 3000 characters of the job's output.
                self.fail(printed.getvalue()[-3000:])
        # The result has exactly a video and a TrueHD sound stream.
        self.assertEqual([t['codec_name'] for t in worker.join_probe(output)['streams']], ['h264', 'truehd'])
        # Start times of all video packets in display order.
        shown = sorted(p['pts'] for p in worker.read_clip_packets(output)[0])
        # Three sections of 2 s at 30 pictures per second is 60 pictures each, 180 in all.
        self.assertEqual(len(shown), 180)
        # Decode the joined file's sound to a comparable signal.
        joined = media.timed_sound(output, RATE)
        # Check each of the three sections.
        for number, clip in enumerate(self.clips):
            # Decode the original clip's sound.
            source = media.timed_sound(clip, RATE)
            # Time of this section's first picture in the joined file (60 pictures per section).
            at = float(shown[number * 60])
            # Why 0.05 s: the first 14 ms of each section are silent, so measuring starts from 50 ms; 30 pictures is 1.001 s.
            # The first 14 ms of each section are silent, so look from 50 ms on. 30 pictures is 1.001 s.
            # Measure how far the joined sound is shifted from the source at offsets 0.05, 0.8 and 1.9 s into the section; [row] unpacks the single result.
            [row] = media.sound_lags([(source, round(1.001 * RATE))], joined, RATE, [at], (0.05, 0.8, 1.9))
            # Each measurement: offset, lag in ms and content difference.
            for offset, lag, difference in row:
                # The shift must not exceed 1 ms; the message names the section and place.
                self.assertLessEqual(abs(lag), 1, f'section {number + 1} at {offset} s: {lag:.3f} ms')
                # The decoded sound must be identical to the source (difference 0).
                self.assertEqual(difference, 0)


# Allows running this file directly.
if __name__ == '__main__':
    # Run the tests when this file is run directly.
    unittest.main()
