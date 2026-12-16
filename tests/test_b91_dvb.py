# Tests for build 91, D-456 and D-457: DVB subtitles, colour for each part of a line, SDH picture tracks and transport streams.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Fast tests with stand-ins; no Vision and no real DVB file (ffmpeg's DVB writer breaks the timestamps, so fakes are used)."""
# io captures printed output; json reads the review file the draft writes.
import io
import json
# os holds the environment; shutil, subprocess and tempfile make a small real source file.
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
# mock swaps real steps for stand-ins.
from unittest import mock

# The repository root; src/engine goes on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import caption_tracks  # noqa: E402  (the CEA plan)
import plain_copy  # noqa: E402  (the plain-copy rules)
import remux_helper as worker  # noqa: E402  (the worker)

# ffmpeg, or None when this machine lacks it.
FFMPEG = shutil.which('ffmpeg')
# Two colours: yellow and cyan.
YELLOW, CYAN = '#FFFF00', '#00FFFF'


# A recognised line the way the reader gives it with per-word boxes: each word has its own colour.
def line_of(text, colours, line_colour=None, **extra):
    # One word dict per word, in order.
    words = [{'text': word, 'x0': 0.1 * i, 'x1': 0.1 * i + 0.05, 'color': colour}
             for i, (word, colour) in enumerate(zip(text.split(' '), colours))]
    # The line with its own colour (the commonest one).
    return dict({'text': text, 'color': line_colour or colours[0], 'words': words}, **extra)


# word_colour_spans: parts of one line in different colours.
class WordColourTests(unittest.TestCase):
    # Scenario: two speakers in one line. Failure: the second colour is lost, as it was before this build.
    def test_two_colours_give_exact_spans(self):
        # Yellow for the first two words, cyan for the rest.
        line = line_of('Hello there Bob', [YELLOW, YELLOW, CYAN])
        spans = worker.word_colour_spans(line)
        # Neighbouring words of one colour are joined, and the space stays with the part before it.
        self.assertEqual(spans, [{'text': 'Hello there ', 'color': YELLOW}, {'text': 'Bob', 'color': CYAN}])
        # The parts always join back to the line's text.
        self.assertEqual(''.join(span['text'] for span in spans), worker.line_text(line))

    # Scenario: one colour only. Failure: needless spans would be written.
    def test_one_colour_gives_none(self):
        self.assertIsNone(worker.word_colour_spans(line_of('Hello there', [YELLOW, YELLOW])))
        # A line with no word boxes at all also gives none.
        self.assertIsNone(worker.word_colour_spans({'text': 'Hello', 'color': YELLOW}))

    # Scenario: the correction table changed a word but not the count. Failure: colours would shift or be dropped.
    def test_a_correction_with_the_same_word_count_still_pairs(self):
        # The reader saw a bar for the word I.
        line = line_of('| am here', [YELLOW, CYAN, CYAN], corrected_text='I am here')
        spans = worker.word_colour_spans(line)
        self.assertEqual(spans, [{'text': 'I ', 'color': YELLOW}, {'text': 'am here', 'color': CYAN}])
        self.assertNotIn('colour_split', line)

    # Scenario: the correction changed the word count. Failure: colours would be paired with the wrong words.
    def test_a_correction_with_another_word_count_falls_back_and_is_flagged(self):
        line = line_of('Hello there Bob', [YELLOW, CYAN, CYAN], corrected_text='Hello there Bob again')
        # No spans: the single line colour is used.
        self.assertIsNone(worker.word_colour_spans(line))
        # The review file says the colour change was not recovered.
        self.assertEqual(line['colour_split'], 'not recovered')


# draft_pgs_subtitles with the compile and reader steps replaced by stand-ins.
class DraftColourTests(unittest.TestCase):
    # Scenario: a two-colour line goes through the draft. Failure: only one colour reaches the draft or the TTML.
    def test_two_colours_reach_the_srt_the_ttml_and_the_colour_reader(self):
        # The environments the reader was run with.
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'a.sup').write_bytes(b'')
            entry = {'file': 'a.sup', 'language': 'eng', 'disposition': {}}
            events = '0 1 1 720 480 0 100 400 300 40\n90000 2 0 720 480 0 0 0 0 0\n'
            line = line_of('Hello there Bob', [YELLOW, YELLOW, CYAN])
            line.update(x=0.1, y=0.8, w=0.5, h=0.05)
            reading = json.dumps({'file': '00000001.png', 'lines': [line]})

            # A stand-in for run(): the decoder prints events, the reader prints the line.
            def fake_run(*args, **kwargs):
                if args[0].endswith('pgs-images') and len(args) == 3:
                    return events
                if args[0].endswith('pgs-ocr'):
                    seen.append(kwargs.get('env'))
                    return reading
                return ''
            with mock.patch.object(worker, 'run', fake_run), mock.patch.object(worker, 'tool', lambda name: name):
                worker.draft_pgs_subtitles(folder, [entry], folder)
            srt = (folder / 'a.ocr-draft.srt').read_text(encoding='utf-8')
            ttml = (folder / 'a.ocr-draft.ttml').read_text(encoding='utf-8')
            review = json.loads((folder / 'a.ocr-review.json').read_text(encoding='utf-8'))
        # The reader was asked for per-word boxes.
        self.assertEqual(seen[0]['PGS_OCR_WORDS'], '1')
        # The draft has one font tag per colour.
        self.assertEqual(srt.count('<font color='), 2)
        self.assertIn(f'<font color="{YELLOW}">Hello there </font><font color="{CYAN}">Bob</font>', srt)
        # The TTML has two coloured parts.
        self.assertEqual(ttml.upper().count(f'TTS:COLOR="{YELLOW}"'.upper()) + ttml.upper().count(f'TTS:COLOR="{CYAN}"'.upper()), 2)
        # The review file keeps the parts.
        self.assertEqual(len(review[0]['lines'][0]['spans']), 2)
        # The colour of each character, as the writer later reads it.
        colours = worker.reviewed_text_colors(srt.strip() + '\n')
        (text, per_character), = colours.values()
        self.assertEqual(text, 'Hello there Bob')
        self.assertEqual(per_character[0], bytes.fromhex('FFFF00'))
        self.assertEqual(per_character[-1], bytes.fromhex('00FFFF'))


# The route for an SDH DVB track going to MP4: it gets a text track, and no old "sidecars only" message.
@unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
class SdhRouteTests(unittest.TestCase):
    # Scenario: an SDH DVB track to MP4. Failure: the track stays a sidecar only, as before this build.
    def test_an_sdh_dvb_track_goes_into_the_reviewed_subtitles(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        # A small real source: video and one text subtitle that the stand-in probe calls a DVB track.
        (folder / 's.srt').write_text('1\n00:00:00,000 --> 00:00:00,900\nHello\n', encoding='utf-8')
        source = folder / 'in.mkv'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=1', '-i', str(folder / 's.srt'),
                        '-c:v', 'libx264', '-c:s', 'srt', str(source)], check=True)
        job = {'source': str(source), 'destination': str(folder / 'out.mp4'), 'subtitles': True, 'aac': False,
               'audio_changes': {}, 'titles': False, 'stereoscopic': 'left_right'}
        real_probe = worker.probe

        # The real probe, with the subtitle track made to look like an SDH DVB track.
        def probe(path, *args, **kwargs):
            movie = real_probe(path, *args, **kwargs)
            for stream in movie['streams']:
                if stream.get('codec_type') == 'subtitle':
                    stream['codec_name'] = 'dvb_subtitle'
                    stream['disposition'] = dict(stream.get('disposition') or {}, hearing_impaired=1)
            return movie

        # The stand-in picture export: one manifest entry with a draft already written.
        def extract(src, movie, tracks, ocr):
            (ocr / 'a.ocr-draft.srt').write_text('1\n00:00:00,000 --> 00:00:00,900\nHello\n', encoding='utf-8')
            return [{'file': 'a.sup', 'source_stream_index': tracks[0]['index'], 'language': 'eng', 'codec': 'dvb_subtitle',
                     'disposition': {'hearing_impaired': 1}, 'ocr_draft': 'a.ocr-draft.srt'}]
        # What the main run is called with, and what the job said.
        captured, said = {}, []

        # The stand-in for the main run: note the arguments and stop.
        def stop(*args, **kwargs):
            captured.update(kwargs)
            raise KeyboardInterrupt('stop here')
        with mock.patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
                mock.patch('sys.stdout', new_callable=io.StringIO), mock.patch.object(worker, 'check_dependencies', return_value=True), \
                mock.patch.object(worker, 'probe', probe), mock.patch.object(worker, 'extract_pgs_sidecars', extract), \
                mock.patch.object(worker, 'draft_pgs_subtitles', lambda *a, **k: None), mock.patch.object(worker, 'remux', stop), \
                mock.patch.object(worker, 'progress', said.append), \
                mock.patch.object(worker, 'report_failure', lambda stage, error: said.append(str(error))):
            try:
                worker.run_native_job(job)
            except (KeyboardInterrupt, SystemExit):
                pass
        # The track went into the reviewed subtitles, so a text track is made.
        self.assertTrue(captured.get('reviewed_subtitles'), said)
        # The old "kept as sidecars to retain the SDH role" line is gone; the new plain one is there.
        self.assertFalse(any('sidecars to retain the SDH role' in line for line in said))
        self.assertTrue(any('keeps that role' in line for line in said))


# Which transport streams go through the full workflow.
class TransportStreamTests(unittest.TestCase):
    # A transport stream description with the given subtitle codec.
    def movie(self, codec, format_name='mpegts'):
        return {'format': {'format_name': format_name}, 'streams': [{'codec_type': 'video', 'codec_name': 'h264'},
                                                                     {'codec_type': 'subtitle', 'codec_name': codec}]}

    # Scenario: DVB in a transport stream. Failure: it is copied plainly and the DVB track is left out of MP4.
    def test_dvb_needs_the_full_workflow_only_with_one_programme(self):
        self.assertTrue(plain_copy.needs_full_workflow(self.movie('dvb_subtitle'), single_programme=True))
        self.assertFalse(plain_copy.needs_full_workflow(self.movie('dvb_subtitle'), single_programme=False))
        self.assertFalse(plain_copy.needs_full_workflow(self.movie('dvb_subtitle')))

    # Scenario: PGS keeps today's rule. Failure: PGS recordings would change route.
    def test_pgs_needs_it_either_way(self):
        self.assertTrue(plain_copy.needs_full_workflow(self.movie('hdmv_pgs_subtitle'), single_programme=True))
        self.assertTrue(plain_copy.needs_full_workflow(self.movie('hdmv_pgs_subtitle'), single_programme=False))

    # Scenario: not a transport stream, or no picture subtitles. Failure: ordinary files would change route.
    def test_other_files_are_unchanged(self):
        self.assertFalse(plain_copy.needs_full_workflow(self.movie('dvb_subtitle', 'matroska,webm'), single_programme=True))
        self.assertFalse(plain_copy.needs_full_workflow(self.movie('subrip'), single_programme=True))


# The CEA loop skips a text track read from an SDH picture subtitle.
class CeaLoopTests(unittest.TestCase):
    # Scenario: the helper the loop uses. Failure: an SDH DVB track would also be made into captions.
    def test_the_helper_names_sdh_picture_tracks_of_every_format(self):
        for codec in ('hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle'):
            self.assertTrue(caption_tracks.sdh_picture_track({'codec_name': codec, 'tags': {'title': 'English SDH'}}), codec)
            self.assertFalse(caption_tracks.sdh_picture_track({'codec_name': codec, 'tags': {'title': 'English'}}), codec)


# The picture shape choice survives the full workflow for a one-programme transport stream.
@unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
class PictureShapeTests(unittest.TestCase):
    # Make a tiny real transport stream and return its path.
    def make_ts(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        source = folder / 'clip.ts'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=1', '-c:v', 'libx264',
                        '-f', 'mpegts', str(source)], check=True)
        return source

    # Scenario: the file goes through the full workflow. Failure: the options sheet loses "Picture shape".
    def test_full_inspection_of_a_transport_stream_lists_picture_shapes(self):
        source = self.make_ts()
        shapes = [{'number': 1, 'name': '4:3', 'times': '0:00', 'seconds': 1.0}]
        with mock.patch.object(plain_copy, 'needs_full_workflow', return_value=True),                 mock.patch.object(worker, 'inspection_shapes', return_value=shapes),                 mock.patch.object(worker, 'embedded_caption_capability', return_value=None):
            report = worker.queue_inspection(worker.probe(source), source)
        self.assertEqual(report['pictureShapes'], shapes)

    # Scenario: the job's picture shape choice. Failure: the temporary MKV always declares the longest-running shape.
    def test_the_temporary_copy_gets_the_picture_shape_choice(self):
        source = self.make_ts()
        folder = source.parent
        job = {'source': str(source), 'destination': str(folder / 'out.mkv'), 'subtitles': True, 'aac': False,
               'audio_changes': {}, 'titles': False, 'pictureShape': 'choose:2'}
        seen = []

        # A stand-in copy that records the choice and stops the job.
        def copy(src, dst, progress, **kwargs):
            seen.append(kwargs.get('picture_shape'))
            raise RuntimeError('stop here')
        with mock.patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
                mock.patch('sys.stdout', new_callable=io.StringIO), mock.patch.object(worker, 'check_dependencies', return_value=True), \
                mock.patch.object(plain_copy, 'needs_full_workflow', return_value=True), \
                mock.patch.object(worker, 'copy_plain', copy), mock.patch.object(worker, 'keep_data_sidecar', return_value=None), \
                mock.patch.object(worker, 'report_failure', lambda stage, error: None):
            try:
                worker.run_native_job(job)
            except SystemExit:
                pass
        self.assertEqual(seen, ['choose:2'])


if __name__ == '__main__':
    unittest.main()
