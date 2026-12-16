# Exercise the whole-file figures shown on the Properties tab.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for whole-file media analysis. No media tools needed."""
# json parses and writes the machine-readable analysis lines the tests inspect.
import json
# Path builds the scratch clip location and the src import path.
from pathlib import Path
# shutil.which finds ffmpeg/ffprobe so the end-to-end test can skip if absent.
import shutil
# subprocess runs ffmpeg to make a small real test clip.
import subprocess
# sys edits the import path so media_analysis can be imported from src.
import sys
# tempfile gives a throw-away folder for the generated clip.
import tempfile
# unittest is the test framework.
import unittest

# Put the repository src folder first so media_analysis is importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module under test: whole-file figures (bit rates, timing breaks, Dolby metadata, loudness) for the Properties tab.
import media_analysis as analysis


# Test helper: turns a string of '0'/'1' characters into a 64-byte Dolby frame header that read_dolby_frame can parse.
# bits is the meaningful start of the header; the rest is zero padded. Returns bytes.
def frame(bits):
    """Pad a string of bits into a Dolby frame header."""
    # Pad to 512 bits (64 bytes), read as one binary integer, and write it back as big-endian bytes (the bit order Dolby uses).
    return int(bits.ljust(512, '0'), 2).to_bytes(64, 'big')


# Protects the packet-statistics helpers in media_analysis: sliding bit-rate windows, file-time
# reporting, time formatting, picture-subtitle counting, stage failure reporting, frame
# reordering and gap/overlap detection. A failure means the Properties tab would show wrong figures.
class BitRateTests(unittest.TestCase):
    # Scenario: five half-second packets; the first two are twice as large. Failure means
    # incomplete windows are counted (inflating or deflating peak rates).
    def test_only_complete_stretches_count(self):
        # Tuples are (start time s, size in bytes, duration s): 1000-byte packets then 500-byte packets.
        timed = [(n * 0.5, 1000 if n < 2 else 500, 0.5) for n in range(5)]
        # Measure rates over 1-second windows.
        found = analysis.window_rates(timed, 1)
        # The window at 0 s holds 2000 bytes = 16000 bit/s; the window at 1 s holds 1000 bytes = 8000 bit/s; windows that would run past the data are not reported.
        self.assertEqual(found, [(16000.0, 0), (8000.0, 1)])
        # A window longer than the data yields nothing.
        self.assertEqual(analysis.window_rates(timed, 10), [])

    # Scenario: data begins at 10 s. Failure means window times restart at 0 instead of using file time.
    def test_times_are_file_times(self):
        # Four packets starting at 10 s.
        timed = [(10 + n * 0.5, 500, 0.5) for n in range(4)]
        # Windows start at 10 s and 11 s.
        self.assertEqual([when for _, when in analysis.window_rates(timed, 1)], [10, 11])

    # Scenario: a time just below zero. Failure means the sign is lost or formatting breaks.
    def test_negative_times(self):
        # Negative seconds are written with a leading minus and millisecond digits.
        self.assertEqual(analysis.clock(-0.005), '-0:00:00.005')

    # Scenario: PGS (picture subtitle) packets, big ones are captions and small ones clear them.
    # Failure means event count or on-screen time is wrong.
    def test_picture_captions(self):
        # Empty packet collection.
        packets = analysis.Packets()
        # Caption at 1 s, cleared at 3 s; caption at 10 s, cleared at 11.5 s.
        for when, size in ((1, 900), (3, 30), (10, 800), (11.5, 30)):
            # Add one keyframe packet with the given time and size (dts, pts, size, key, duration).
            packets.add(when, when, size, True, 0.0)
        # Two events, 2 s + 1.5 s = 3.5 s on screen.
        self.assertEqual(analysis.subtitle_lines('hdmv_pgs_subtitle', packets),
                         ['  Subtitle events              : 2', '  Time on screen               : 0:00:03.500'])

    # Scenario: each caption is several tiny PGS segments close together. Failure means segments
    # are counted as separate events or fades are missed.
    def test_picture_captions_split_into_segments(self):
        packets = analysis.Packets()
        # Four display sets, each made of several segment sizes.
        for when, sizes in ((1, (22, 13, 400, 900, 3)), (3, (14, 13, 3)), (10, (22, 900, 3)), (10.5, (14, 400, 3))):
            # Add each segment 10 microseconds after the previous one.
            for number, size in enumerate(sizes):
                # Segment packet with a tiny time offset.
                packets.add(when + number * 0.00001, when + number * 0.00001, size, True, 0.0)
        # Expect two events, one change while on screen, and 2 s on screen with the open-ended last caption noted.
        self.assertEqual(analysis.subtitle_lines('hdmv_pgs_subtitle', packets), [
            '  Subtitle events              : 2',
            '  Changes while on screen      : 1 (fades, or a caption replacing another)',
            '  Time on screen               : 0:00:02.000 (the last caption has no end time)'])

    # Scenario: the loudness stage raises. Failure means a crashed stage still reports success.
    def test_a_failed_stage_is_reported_as_incomplete(self):
        # Stand-in for loudness that always fails.
        def fail(*_):
            # Simulate a missing tool.
            raise RuntimeError('missing')

        # Remember the real functions to restore them.
        saved = analysis.probe, analysis.loudness
        # Swap in an empty probe result and the failing loudness.
        analysis.probe, analysis.loudness = lambda path: {'format': {}, 'streams': []}, fail
        # try/finally guarantees the real functions come back even if the assert fails.
        try:
            # analyse must return False (incomplete); output lines are discarded.
            self.assertFalse(analysis.analyse('x', {'loudness'}, emit=lambda line: None))
        finally:
            # Restore the real functions.
            analysis.probe, analysis.loudness = saved

    # Scenario: video with B-frames, where decode order differs from show order, plus a packet
    # with no time. Failure means pictures are listed in decode order or the untimed one is kept.
    def test_reordered_pictures_are_shown_in_order(self):
        packets = analysis.Packets()
        # Presentation times as stored in decode order; None means missing.
        for pts in (0.0, 0.08, 0.04, None):
            # No decode time, only the presentation time.
            packets.add(None, pts, 100, False, 0.04)
        # Sorted by show time, missing time dropped.
        self.assertEqual([when for when, _ in analysis.shown_packets(packets)], [0.0, 0.04, 0.08])

    # Scenario: a 0.12 s hole and a 0.03 s overlap among 0.04 s frames. Failure means breaks
    # are missed or the typical frame length is wrong.
    def test_gaps_and_overlaps(self):
        # Inputs are (start, duration) pairs.
        gaps, overlaps, typical = analysis.timing_breaks([(0, .04), (.04, .04), (.2, .04), (.21, .04), (.25, .04)])
        # Exactly one gap and one overlap.
        self.assertEqual((len(gaps), len(overlaps)), (1, 1))
        # The typical frame length is 40 ms.
        self.assertAlmostEqual(typical, .04)


# Protects the Dolby (AC-3/E-AC-3) frame-header reader and its report: compression
# gain conversions, stereo settings, timing, rejection of junk, extension frames and format changes.
# Failure means dialogue-level and dynamic-range figures shown to the user are wrong.
class DolbyTests(unittest.TestCase):
    # Scenario: the coded compr/dynrng words 0 and 0x80. Failure means the decibel conversion is off.
    def test_compression_words(self):
        # Word 0 means no gain change.
        self.assertAlmostEqual(analysis.compr_decibels(0), -0.0, places=2)
        # Same for dynrng.
        self.assertAlmostEqual(analysis.dynrng_decibels(0), 0.0, places=2)
        # 0x80 is the extreme compr setting, about -48.16 dB.
        self.assertAlmostEqual(analysis.compr_decibels(0x80), -48.16, places=2)
        # 0x80 for dynrng is about -24.08 dB.
        self.assertAlmostEqual(analysis.dynrng_decibels(0x80), -24.08, places=2)

    # Scenario: a hand-built AC-3 header. Failure means dialnorm, bit rate, frame length or gains are mis-read.
    def test_reads_ac3_stereo_settings(self):
        # 48 kHz, 224 kb/s, bsid 8, stereo, dialnorm 27, compr present, then dynrng present in block 0.
        # The header as bit fields: sync word, fields for rate, size code, bsid, mode, dialnorm and gain words.
        bits = ('0000101101110111' + '0' * 16 + '00' + '010110' + '01000' + '000' + '010' + '00' + '0' + '11011'
                + '1' + '00000000' + '0' + '0' + '00' + '0' + '0' + '0' + '00' + '00' + '1' + '00000000')
        # Parse; returns the facts and the frame length in bytes.
        found, length = analysis.read_dolby_frame(frame(bits))
        # Dialnorm -27 dB, 224 kb/s, frame 896 bytes.
        self.assertEqual((found['dialnorm'], found['kbps'], length), (-27, 224, 896))
        # compr present, zero gain.
        self.assertAlmostEqual(found['compr'], 0.0, places=2)
        # dynrng present, zero gain.
        self.assertAlmostEqual(found['dynrng'], 0.0, places=2)

    # Scenario: byte offsets mapped to packet times. Failure means frame times drift from the real packets.
    def test_frame_times_follow_packets(self):
        packets = analysis.Packets()
        # Three packets, with a jump after the second.
        for when in (5.0, 5.032, 9.0):
            # Each packet is 100 bytes and 32 ms long.
            packets.add(when, when, 100, True, 0.032)
        # Build the byte-offset to time clock.
        clock = analysis.FrameClock(packets)
        # Offsets 0/100/200 land on each packet's own time.
        self.assertEqual([clock.at(offset, 0.032) for offset in (0, 100, 200)], [5.0, 5.032, 9.0])

    # Scenario: header with a reserved sample-rate code. Failure means junk is accepted as audio.
    def test_reserved_sample_rate_is_not_a_frame(self):
        # Sync word then header fields, including the reserved sample-rate code.
        bits = '0000101101110111' + '00' + '000' + '00001111111' + '11' + '11' + '010' + '0' + '10000'
        # Must return None.
        self.assertIsNone(analysis.read_dolby_frame(frame(bits)))

    # Scenario: a report where 8 extension frames follow the core. Failure means the user is not told extension data exists.
    def test_extension_frames_are_declared(self):
        # Core facts: 48 kHz, 3/2 + LFE, 576 kb/s.
        base = {'format': 'AC-3', 'rate': 48000, 'mode': 7, 'lfe': 1, 'kbps': 576, 'dialnorm': -27, 'compr': None}
        # Build the report text with 8 extension frames.
        report = '\n'.join(analysis.dolby_report([(0, base)], 1, 8))
        # The core format heading appears.
        self.assertIn('Core format at the start', report)
        # The extension count appears.
        self.assertIn('(8 in total)', report)

    # Scenario: all-zero bytes. Failure means non-Dolby data is parsed.
    def test_rejects_other_data(self):
        # No sync word, so None.
        self.assertIsNone(analysis.read_dolby_frame(bytes(64)))

    # Scenario: the stream switches from stereo to 5.1 at 1 s. Failure means the change is not reported.
    def test_reports_format_changes(self):
        # Starting facts: stereo, no LFE, 224 kb/s.
        base = {'format': 'AC-3', 'rate': 48000, 'mode': 2, 'lfe': 0, 'kbps': 224, 'dialnorm': -27, 'compr': None,
                'dynrng': 1.0}
        # Second entry changes mode, LFE and rate.
        report = '\n'.join(analysis.dolby_report([(0, base), (1, dict(base, mode=7, lfe=1, kbps=448))]))
        # One change recorded.
        self.assertIn('Format changes               : 1', report)
        # Change time and new layout shown.
        self.assertIn('from 0:00:01.000: AC-3 3/2 + LFE', report)
        # compr of None prints as not present.
        self.assertIn('compr (heavy compression)    : not present', report)


# Protects the machine-readable facts record: each printed line must carry the same figure as
# its structured fact (#349, package P3), NaN/infinity must never reach the JSON, and a real run
# must print matching text and facts. Failure means the app and the text report disagree.
class StructuredFacts(unittest.TestCase):
    """The facts line carries the same figures as the text (#349, package P3)."""

    # Clear the global fact record so tests do not see each other's facts.
    def setUp(self):
        # RECORD is module-level state, so it must be reset.
        analysis.RECORD.reset()

    # Helper: flatten all recorded sections into a dict keyed by fact id.
    def facts(self):
        # Dictionary comprehension over every section's facts.
        return {f['id']: f for facts in analysis.RECORD.sections.values() for f in facts}

    # Scenario: report_line prints a line and records a fact. Failure means the two can diverge.
    def test_a_text_line_and_its_fact_come_from_one_step(self):
        # Produce the line with an optional trailing note.
        text = analysis.report_line('True peak', '0.5 dBFS', 'loudness.true_peak', 0.5, note='  (reaches full scale)')
        # Label is padded to a fixed column, value and note follow.
        self.assertEqual(text, '  True peak                    : 0.5 dBFS  (reaches full scale)')
        # The recorded fact has id, label, value, level and numeric value.
        self.assertEqual(self.facts()['loudness.true_peak'], {'id': 'loudness.true_peak', 'label': 'True peak',
                                                              'value': '0.5 dBFS', 'level': 'standard', 'number': 0.5})

    # Scenario: constant 1000-byte half-second packets. Failure means displayed and recorded rates differ.
    def test_bit_rates_are_recorded_with_the_numbers_the_text_shows(self):
        # Six packets: a steady 16 kb/s.
        timed = [(n * 0.5, 1000, 0.5) for n in range(6)]
        # Generate text and record facts.
        lines = analysis.bit_rate_lines(timed)
        # Read back the facts.
        found = self.facts()
        # Numeric average in bit/s.
        self.assertEqual(found['scan.average_bitrate']['number'], 16000.0)
        # The text shows kb/s.
        self.assertIn('16 kb/s', lines[0])
        # The fact's display value matches the text.
        self.assertEqual(found['scan.average_bitrate']['value'], '16 kb/s')
        # Peak over one second also recorded.
        self.assertEqual(found['scan.max_bitrate_1s']['number'], 16000.0)

    # Scenario: empty gap list, one overlap, two subtitle packets. Failure means 'none found' is not recorded as a fact.
    def test_gaps_subtitles_and_nothing_found_are_recorded(self):
        # No gaps: should record 'none' with number 0.
        analysis.break_line('Timing gaps', [], 'scan.timing_gaps')
        # One overlap of 0.25 s at 1.0 s.
        analysis.break_line('Timing overlaps', [(1.0, 0.25)], 'scan.timing_overlaps')
        # Packets for the subtitle step.
        packets = analysis.Packets()
        # One caption and its clearing packet.
        for when, size in ((1, 900), (3, 30)):
            # Add a packet.
            packets.add(when, when, size, True, 0.0)
        # Record subtitle facts; the returned text is not needed.
        analysis.subtitle_lines('hdmv_pgs_subtitle', packets)
        # Read back.
        found = self.facts()
        # No gaps recorded as 'none'/0.
        self.assertEqual((found['scan.timing_gaps']['value'], found['scan.timing_gaps']['number']), ('none', 0))
        # One overlap counted.
        self.assertEqual(found['scan.timing_overlaps']['number'], 1)
        # One subtitle event counted.
        self.assertEqual(found['scan.subtitle_events']['number'], 1)

    # Scenario: not-a-number and infinity are recorded. Failure means invalid JSON is emitted and the app cannot read it.
    def test_nan_and_infinity_never_reach_the_facts_line(self):
        # Record NaN.
        analysis.RECORD.add('x.nan', 'Nan', 'n/a', float('nan'))
        # Record infinity.
        analysis.RECORD.add('x.inf', 'Inf', 'n/a', float('inf'))
        # allow_nan=False raises if a non-finite number remains.
        text = json.dumps(analysis.RECORD.document('scan'), allow_nan=False)
        # The numeric field is dropped entirely.
        self.assertNotIn('number', text)

    # Scenario: a target stream and group are set. Failure means facts cannot be matched to the stream in the app.
    def test_the_document_names_the_stream_and_the_group(self):
        # Select stream 3 and a group heading.
        analysis.RECORD.target, analysis.RECORD.group = 3, 'Loudness and peaks'
        # Record one fact.
        analysis.report_line('True peak', '-1 dBFS', 'loudness.true_peak', -1.0)
        # Build the stage document.
        document = analysis.RECORD.document('loudness')
        # Stage, stream index and group must be carried through.
        self.assertEqual((document['stage'], document['sections'][0]['streamIndex'], document['sections'][0]['group']),
                         ('loudness', 3, 'Loudness and peaks'))

    # Skipped when FFmpeg or FFprobe is missing.
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg and FFprobe are needed')
    # Scenario: a real analyse() run on a 4 s generated clip. Failure means the facts line and text report disagree end to end.
    def test_a_real_run_prints_the_text_and_matching_facts(self):
        # Scratch folder removed afterwards.
        with tempfile.TemporaryDirectory() as holder:
            # Where the clip goes.
            clip = Path(holder) / 'clip.mkv'
            # Generate 4 s of test picture plus a 440 Hz tone (MPEG-4 video, AC-3 audio, keyframe every 25 frames).
            subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-f',
                            'lavfi', '-i', 'sine=frequency=440:d=4', '-c:v', 'mpeg4', '-g', '25', '-c:a', 'ac3', str(clip)],
                           check=True, timeout=120)
            # Collect emitted lines.
            lines = []
            # Run all three stages; must succeed.
            self.assertTrue(analysis.analyse(str(clip), {'scan', 'loudness', 'picture'}, emit=lines.append))
            # Facts documents: the part after '=' on each facts line.
            documents = [json.loads(l.split('=', 1)[1]) for l in lines if l.startswith('MEEDYA_ANALYSIS_FACTS=')]
            # Text reports: same, for the text lines.
            texts = [json.loads(l.split('=', 1)[1]) for l in lines if l.startswith('MEEDYA_ANALYSIS=')]
            # One document per stage, in order.
            self.assertEqual([d['stage'] for d in documents], ['scan', 'loudness', 'picture'])
            # Index the scan facts by id.
            scan = {f['id']: f for section in documents[0]['sections'] for f in section['facts']}
            # Average bit rate is recorded.
            self.assertIn('scan.average_bitrate', scan)
            # Duration is recorded.
            self.assertIn('scan.duration', scan)
            # Each of these facts' leading number must also appear in the text.
            for fact in (scan['scan.keyframes'], scan['scan.packets'], scan['scan.average_bitrate']):
                # Compare ignoring thousands commas.
                self.assertIn(fact['value'].split(' ')[0].replace(',', ''), texts[0].replace(',', ''))
            # Find the true-peak fact.
            peak = [f for section in documents[1]['sections'] for f in section['facts'] if f['id'] == 'loudness.true_peak']
            # It must exist.
            self.assertTrue(peak)
            # Its value is in the loudness text.
            self.assertIn(peak[0]['value'], texts[1])
            # Every document must serialise as strict JSON.
            for stage in documents:
                # Raises if NaN/infinity leaked.
                json.dumps(stage, allow_nan=False)


    # Scenario: FFmpeg prints a loudness summary with no LRA line. Failure means the whole loudness stage crashes (float(None)).
    def test_a_loudness_summary_without_a_range_does_not_crash(self):
        """float(None) used to stop the whole loudness stage when FFmpeg printed no LRA line."""
        # Remember the real functions.
        saved = analysis.run_tool, analysis.find
        # Fake FFmpeg output: integrated -23 LUFS, peak -1 dBFS, no range.
        analysis.run_tool = lambda command: 'Summary:\n  Integrated loudness:\n    I:         -23.0 LUFS\n  True peak:\n    Peak:      -1.0 dBFS\n'
        # Pretend the tool is found by its name.
        analysis.find = lambda name: name
        # Restore the real functions afterwards no matter what.
        try:
            # Fake probe: one stereo AAC track.
            movie = {'format': {}, 'streams': [{'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2,
                                                 'tags': {}}]}
            # Run the loudness stage on the fake.
            text = analysis.loudness('x', movie, [])
        finally:
            # Restore.
            analysis.run_tool, analysis.find = saved
        # The missing range is reported as not measured.
        self.assertIn('not measured', text)
        # The range fact carries no numeric value.
        self.assertNotIn('number', self.facts()['loudness.range'])
        # The integrated loudness was still recorded.
        self.assertEqual(self.facts()['loudness.integrated']['number'], -23.0)


# Run every test class in this file when it is executed directly (the guard is last, so no class is skipped).
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
