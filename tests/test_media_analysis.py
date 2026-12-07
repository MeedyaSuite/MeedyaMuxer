# Exercise the whole-file figures shown on the Properties tab.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for whole-file media analysis. No media tools needed."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import media_analysis as analysis


def frame(bits):
    """Pad a string of bits into a Dolby frame header."""
    return int(bits.ljust(512, '0'), 2).to_bytes(64, 'big')


class BitRateTests(unittest.TestCase):
    def test_only_complete_stretches_count(self):
        timed = [(n * 0.5, 1000 if n < 2 else 500, 0.5) for n in range(5)]
        found = analysis.window_rates(timed, 1)
        self.assertEqual(found, [(16000.0, 0), (8000.0, 1)])
        self.assertEqual(analysis.window_rates(timed, 10), [])

    def test_times_are_file_times(self):
        timed = [(10 + n * 0.5, 500, 0.5) for n in range(4)]
        self.assertEqual([when for _, when in analysis.window_rates(timed, 1)], [10, 11])

    def test_negative_times(self):
        self.assertEqual(analysis.clock(-0.005), '-0:00:00.005')

    def test_picture_captions(self):
        packets = analysis.Packets()
        for when, size in ((1, 900), (3, 30), (10, 800), (11.5, 30)):
            packets.add(when, when, size, True, 0.0)
        self.assertEqual(analysis.subtitle_lines('hdmv_pgs_subtitle', packets),
                         ['  Subtitle events              : 2', '  Time on screen               : 0:00:03.500'])

    def test_picture_captions_split_into_segments(self):
        packets = analysis.Packets()
        for when, sizes in ((1, (22, 13, 400, 900, 3)), (3, (14, 13, 3)), (10, (22, 900, 3)), (10.5, (14, 400, 3))):
            for number, size in enumerate(sizes):
                packets.add(when + number * 0.00001, when + number * 0.00001, size, True, 0.0)
        self.assertEqual(analysis.subtitle_lines('hdmv_pgs_subtitle', packets), [
            '  Subtitle events              : 2',
            '  Changes while on screen      : 1 (fades, or a caption replacing another)',
            '  Time on screen               : 0:00:02.000 (the last caption has no end time)'])

    def test_a_failed_stage_is_reported_as_incomplete(self):
        def fail(*_):
            raise RuntimeError('missing')

        saved = analysis.probe, analysis.loudness
        analysis.probe, analysis.loudness = lambda path: {'format': {}, 'streams': []}, fail
        try:
            self.assertFalse(analysis.analyse('x', {'loudness'}, emit=lambda line: None))
        finally:
            analysis.probe, analysis.loudness = saved

    def test_reordered_pictures_are_shown_in_order(self):
        packets = analysis.Packets()
        for pts in (0.0, 0.08, 0.04, None):
            packets.add(None, pts, 100, False, 0.04)
        self.assertEqual([when for when, _ in analysis.shown_packets(packets)], [0.0, 0.04, 0.08])

    def test_gaps_and_overlaps(self):
        gaps, overlaps, typical = analysis.timing_breaks([(0, .04), (.04, .04), (.2, .04), (.21, .04), (.25, .04)])
        self.assertEqual((len(gaps), len(overlaps)), (1, 1))
        self.assertAlmostEqual(typical, .04)


class DolbyTests(unittest.TestCase):
    def test_compression_words(self):
        self.assertAlmostEqual(analysis.compr_decibels(0), -0.0, places=2)
        self.assertAlmostEqual(analysis.dynrng_decibels(0), 0.0, places=2)
        self.assertAlmostEqual(analysis.compr_decibels(0x80), -48.16, places=2)
        self.assertAlmostEqual(analysis.dynrng_decibels(0x80), -24.08, places=2)

    def test_reads_ac3_stereo_settings(self):
        # 48 kHz, 224 kb/s, bsid 8, stereo, dialnorm 27, compr present, then dynrng present in block 0.
        bits = ('0000101101110111' + '0' * 16 + '00' + '010110' + '01000' + '000' + '010' + '00' + '0' + '11011'
                + '1' + '00000000' + '0' + '0' + '00' + '0' + '0' + '0' + '00' + '00' + '1' + '00000000')
        found, length = analysis.read_dolby_frame(frame(bits))
        self.assertEqual((found['dialnorm'], found['kbps'], length), (-27, 224, 896))
        self.assertAlmostEqual(found['compr'], 0.0, places=2)
        self.assertAlmostEqual(found['dynrng'], 0.0, places=2)

    def test_frame_times_follow_packets(self):
        packets = analysis.Packets()
        for when in (5.0, 5.032, 9.0):
            packets.add(when, when, 100, True, 0.032)
        clock = analysis.FrameClock(packets)
        self.assertEqual([clock.at(offset, 0.032) for offset in (0, 100, 200)], [5.0, 5.032, 9.0])

    def test_reserved_sample_rate_is_not_a_frame(self):
        bits = '0000101101110111' + '00' + '000' + '00001111111' + '11' + '11' + '010' + '0' + '10000'
        self.assertIsNone(analysis.read_dolby_frame(frame(bits)))

    def test_extension_frames_are_declared(self):
        base = {'format': 'AC-3', 'rate': 48000, 'mode': 7, 'lfe': 1, 'kbps': 576, 'dialnorm': -27, 'compr': None}
        report = '\n'.join(analysis.dolby_report([(0, base)], 1, 8))
        self.assertIn('Core format at the start', report)
        self.assertIn('(8 in total)', report)

    def test_rejects_other_data(self):
        self.assertIsNone(analysis.read_dolby_frame(bytes(64)))

    def test_reports_format_changes(self):
        base = {'format': 'AC-3', 'rate': 48000, 'mode': 2, 'lfe': 0, 'kbps': 224, 'dialnorm': -27, 'compr': None,
                'dynrng': 1.0}
        report = '\n'.join(analysis.dolby_report([(0, base), (1, dict(base, mode=7, lfe=1, kbps=448))]))
        self.assertIn('Format changes               : 1', report)
        self.assertIn('from 0:00:01.000: AC-3 3/2 + LFE', report)
        self.assertIn('compr (heavy compression)    : not present', report)


if __name__ == '__main__':
    unittest.main()


class StructuredFacts(unittest.TestCase):
    """The facts line carries the same figures as the text (#349, package P3)."""

    def setUp(self):
        analysis.RECORD.reset()

    def facts(self):
        return {f['id']: f for facts in analysis.RECORD.sections.values() for f in facts}

    def test_a_text_line_and_its_fact_come_from_one_step(self):
        text = analysis.report_line('True peak', '0.5 dBFS', 'loudness.true_peak', 0.5, note='  (reaches full scale)')
        self.assertEqual(text, '  True peak                    : 0.5 dBFS  (reaches full scale)')
        self.assertEqual(self.facts()['loudness.true_peak'], {'id': 'loudness.true_peak', 'label': 'True peak',
                                                              'value': '0.5 dBFS', 'level': 'standard', 'number': 0.5})

    def test_bit_rates_are_recorded_with_the_numbers_the_text_shows(self):
        timed = [(n * 0.5, 1000, 0.5) for n in range(6)]
        lines = analysis.bit_rate_lines(timed)
        found = self.facts()
        self.assertEqual(found['scan.average_bitrate']['number'], 16000.0)
        self.assertIn('16 kb/s', lines[0])
        self.assertEqual(found['scan.average_bitrate']['value'], '16 kb/s')
        self.assertEqual(found['scan.max_bitrate_1s']['number'], 16000.0)

    def test_gaps_subtitles_and_nothing_found_are_recorded(self):
        analysis.break_line('Timing gaps', [], 'scan.timing_gaps')
        analysis.break_line('Timing overlaps', [(1.0, 0.25)], 'scan.timing_overlaps')
        packets = analysis.Packets()
        for when, size in ((1, 900), (3, 30)):
            packets.add(when, when, size, True, 0.0)
        analysis.subtitle_lines('hdmv_pgs_subtitle', packets)
        found = self.facts()
        self.assertEqual((found['scan.timing_gaps']['value'], found['scan.timing_gaps']['number']), ('none', 0))
        self.assertEqual(found['scan.timing_overlaps']['number'], 1)
        self.assertEqual(found['scan.subtitle_events']['number'], 1)

    def test_nan_and_infinity_never_reach_the_facts_line(self):
        analysis.RECORD.add('x.nan', 'Nan', 'n/a', float('nan'))
        analysis.RECORD.add('x.inf', 'Inf', 'n/a', float('inf'))
        text = json.dumps(analysis.RECORD.document('scan'), allow_nan=False)
        self.assertNotIn('number', text)

    def test_the_document_names_the_stream_and_the_group(self):
        analysis.RECORD.target, analysis.RECORD.group = 3, 'Loudness and peaks'
        analysis.report_line('True peak', '-1 dBFS', 'loudness.true_peak', -1.0)
        document = analysis.RECORD.document('loudness')
        self.assertEqual((document['stage'], document['sections'][0]['streamIndex'], document['sections'][0]['group']),
                         ('loudness', 3, 'Loudness and peaks'))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg and FFprobe are needed')
    def test_a_real_run_prints_the_text_and_matching_facts(self):
        with tempfile.TemporaryDirectory() as holder:
            clip = Path(holder) / 'clip.mkv'
            subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-f',
                            'lavfi', '-i', 'sine=frequency=440:d=4', '-c:v', 'mpeg4', '-g', '25', '-c:a', 'ac3', str(clip)],
                           check=True, timeout=120)
            lines = []
            self.assertTrue(analysis.analyse(str(clip), {'scan', 'loudness', 'picture'}, emit=lines.append))
            documents = [json.loads(l.split('=', 1)[1]) for l in lines if l.startswith('MEEDYA_ANALYSIS_FACTS=')]
            texts = [json.loads(l.split('=', 1)[1]) for l in lines if l.startswith('MEEDYA_ANALYSIS=')]
            self.assertEqual([d['stage'] for d in documents], ['scan', 'loudness', 'picture'])
            scan = {f['id']: f for section in documents[0]['sections'] for f in section['facts']}
            self.assertIn('scan.average_bitrate', scan)
            self.assertIn('scan.duration', scan)
            for fact in (scan['scan.keyframes'], scan['scan.packets'], scan['scan.average_bitrate']):
                self.assertIn(fact['value'].split(' ')[0].replace(',', ''), texts[0].replace(',', ''))
            peak = [f for section in documents[1]['sections'] for f in section['facts'] if f['id'] == 'loudness.true_peak']
            self.assertTrue(peak)
            self.assertIn(peak[0]['value'], texts[1])
            for stage in documents:
                json.dumps(stage, allow_nan=False)


    def test_a_loudness_summary_without_a_range_does_not_crash(self):
        """float(None) used to stop the whole loudness stage when FFmpeg printed no LRA line."""
        saved = analysis.run_tool, analysis.find
        analysis.run_tool = lambda command: 'Summary:\n  Integrated loudness:\n    I:         -23.0 LUFS\n  True peak:\n    Peak:      -1.0 dBFS\n'
        analysis.find = lambda name: name
        try:
            movie = {'format': {}, 'streams': [{'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2,
                                                 'tags': {}}]}
            text = analysis.loudness('x', movie, [])
        finally:
            analysis.run_tool, analysis.find = saved
        self.assertIn('not measured', text)
        self.assertNotIn('number', self.facts()['loudness.range'])
        self.assertEqual(self.facts()['loudness.integrated']['number'], -23.0)
