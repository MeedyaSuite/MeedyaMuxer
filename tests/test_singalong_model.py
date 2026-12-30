# Sing-along model and writers: detection, line texts, colour swaps, not-recovered lines, ASS, WebVTT, TTML, SRT, tx3g samples (D-447, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

On synthetic tracks (no real disc data): the detector says yes to a sweep track and no to plain and speaker-colour tracks; a
line whose text could not be matched to its words is listed as "colours not recovered" and is never dropped; every writer
carries every swap at its time with the disc colours (or the brightened ones, which keep each colour's hue); and the
\\k karaoke tags are not used. Text reading is replaced by lines built from the pixel word boxes, because Apple Vision is not run here."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import singalong as sg
import singalong_fixtures as fx

CLANG = shutil.which('clang') or '/usr/bin/clang'
LINES = [{'start': 1.0, 'widths': [120, 200, 90, 160], 'step': 0.5}, {'start': 6.0, 'widths': [150, 110, 180], 'step': 0.6},
         {'start': 11.0, 'widths': [100, 100], 'step': 0.8}]
WORDS = ['ONE', 'TWO', 'THREE', 'FOUR']


# Pretend text reading: one OCR line per cue whose words sit where the pixel words are (within a few pixels).
def fake_ocr(cues, confidence=1.0, drop_word=None):
    """Return the lines a perfect reader would give for the cues."""
    out = []
    for number, cue in enumerate(cues):
        words = [{'text': WORDS[k], 'x0': w['box'][0] + 3, 'x1': w['box'][1] - 3} for k, w in enumerate(cue['words'])]
        if drop_word == number:
            words = words[:-1]
        out.append({'text': ' '.join(w['text'] for w in words), 'confidence': confidence, 'words': words})
    return out


@unittest.skipUnless(Path(CLANG).exists(), 'clang is needed to compile pgs_states.c')
class SingAlongModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.program = sg.compile_reader(ROOT / 'src' / 'engine' / 'pgs_states.c', Path(cls.folder.name) / 'pgs_states')
        data, cls.expected = fx.sing_along_track(LINES)
        cls.sup = Path(cls.folder.name) / 'sing.sup'
        cls.sup.write_bytes(data)
        cls.states = sg.read_states(cls.program, cls.sup)
        cls.cues = sg.clean_cues(cls.states)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    # A sweep track is detected; the numbers behind the answer are reported.
    def test_detects_a_sweep_track(self):
        ok, numbers = sg.detect(self.states)
        self.assertTrue(ok, numbers)
        self.assertGreaterEqual(numbers['words_with_a_sweep'], 8)

    # Plain tracks are never sing-along: one colour, and a speaker colour per line.
    def test_plain_tracks_are_not_detected(self):
        for name, data in (('plain', fx.ordinary_track()), ('speakers', fx.ordinary_track(speakers=True))):
            path = Path(self.folder.name) / (name + '.sup')
            path.write_bytes(data)
            ok, numbers = sg.detect(sg.read_states(self.program, path))
            self.assertFalse(ok, (name, numbers))

    # An empty file and a file that is not PGS are not sing-along either.
    def test_empty_and_garbage_are_not_detected(self):
        for name, data in (('empty', b''), ('junk', b'this is not a subtitle file' * 20)):
            path = Path(self.folder.name) / (name + '.sup')
            path.write_bytes(data)
            self.assertFalse(sg.detect(sg.read_states(self.program, path))[0], name)

    # A track with only one clean sweep line is not enough evidence: when unsure it is treated as ordinary.
    def test_one_line_is_not_enough(self):
        data, _ = fx.sing_along_track(LINES[:1])
        path = Path(self.folder.name) / 'one.sup'
        path.write_bytes(data)
        self.assertFalse(sg.detect(sg.read_states(self.program, path))[0])

    # The model has every cue, every word with its first colour at the cue start, and the swap times of the fixture.
    def test_model_swaps_match_the_fixture(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        self.assertEqual(len(model['cues']), 3)
        self.assertEqual(model['review'], [])
        for cue, want in zip(model['cues'], self.expected):
            self.assertEqual(cue['status'], 'ok')
            for word, times in zip(cue['words'], want['words']):
                swaps = {s['state']: s['t'] - 100.0 for s in word['swaps']}
                self.assertEqual(word['swaps'][0]['t'], cue['start'])
                self.assertAlmostEqual(swaps['current'], times['current'], delta=1 / 12 + 1e-3)
                self.assertAlmostEqual(swaps['sung'], times['sung'], delta=1 / 12 + 1e-3)
                self.assertEqual({s['rgb'] for s in word['swaps']} - {'#8B8A83', '#928F77', '#8C8758'}, set())

    # Brightening is the default; it keeps each colour's hue, keeps the three states clearly apart, and the exact disc colours stay in the model.
    def test_brighten_is_default_and_keeps_states_apart_and_disc_colours(self):
        import colorsys
        exact = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        self.assertEqual(exact['colours'], {'unsung': '#8B8A83', 'current': '#928F77', 'sung': '#8C8758'})
        self.assertFalse(exact['brightened'])
        bright = sg.build_model(self.states, fake_ocr(self.cues))
        self.assertTrue(bright['brightened'])
        self.assertEqual(bright['disc_colours'], exact['colours'])
        def rgb(text):
            return [int(text[i:i + 2], 16) for i in (1, 3, 5)]
        for name in sg.STATES:
            old, new = rgb(exact['colours'][name]), rgb(bright['colours'][name])
            self.assertGreater(max(new), max(old))
            self.assertAlmostEqual(colorsys.rgb_to_hsv(*[c / 255 for c in old])[0], colorsys.rgb_to_hsv(*[c / 255 for c in new])[0], delta=0.01)
        colours = [rgb(bright['colours'][n]) for n in sg.STATES]
        for a in range(3):
            for b in range(a + 1, 3):
                distance = sum((x - y) ** 2 for x, y in zip(colours[a], colours[b])) ** 0.5
                self.assertGreater(distance, 35, (a, b, colours))
        # Every swap records the exact disc colour beside the shown one; the review list too.
        for cue in bright['cues']:
            for word in cue['words']:
                for swap in word['swaps']:
                    self.assertEqual(swap['disc_rgb'], exact['colours'][swap['state']])
        ocr = fake_ocr(self.cues, drop_word=0)
        review = sg.build_model(self.states, ocr)['review']
        self.assertEqual(review[0]['disc_colours'], exact['colours'])

    # A line with a different number of words in the text than in the pixels is listed, kept, and drawn in one colour.
    def test_word_count_mismatch_is_listed_not_dropped(self):
        model = sg.build_model(self.states, fake_ocr(self.cues, drop_word=0), brighten=False)
        self.assertEqual([r['id'] for r in model['review']], [0])
        self.assertEqual(model['cues'][0]['status'], 'colours not recovered')
        self.assertIn('no text under it', model['review'][0]['reasons'][0])
        self.assertEqual(len(model['cues']), 3)
        self.assertIn('1 lines are marked', ' '.join(model['notes']))

    # The reader joins two words into one token ("WEMISBEHAVE"): the pixel words stay the truth, the token is divided at the gap by
    # position, the colours are kept and the line is listed as "text split by position" (D-451).
    def test_a_token_joining_two_pixel_words_is_split_at_the_gap(self):
        ocr = fake_ocr(self.cues)
        words = ocr[0]['words']
        joined = {'text': words[1]['text'] + words[2]['text'], 'x0': words[1]['x0'], 'x1': words[2]['x1']}
        ocr[0]['words'] = [words[0], joined] + words[3:]
        model = sg.build_model(self.states, ocr, brighten=False)
        cue = model['cues'][0]
        self.assertEqual(cue['status'], 'ok')
        texts = [w['text'] for w in cue['words']]
        # The letters are all kept, in order, over the same number of words as the pixels; where the cut falls is an estimate.
        self.assertEqual(len(texts), len(fake_ocr(self.cues)[0]['words']))
        self.assertEqual(''.join(texts[1:3]), 'TWOTHREE')
        self.assertTrue(texts[1] and texts[2])
        self.assertEqual(texts[0], 'ONE')
        self.assertTrue(cue['text_split_by_position'])
        self.assertEqual([r['id'] for r in model['split_by_position']], [0])
        self.assertEqual(model['review'], [])
        self.assertTrue(all(len(w['swaps']) >= 1 for w in cue['words']))

    # Two tokens that sit inside one pixel word (the pixels show one word, the reader two) are joined with a space.
    def test_two_tokens_in_one_pixel_word_are_joined(self):
        ocr = fake_ocr(self.cues)
        words = ocr[0]['words']
        mid = (words[0]['x0'] + words[0]['x1']) / 2
        ocr[0]['words'] = [{'text': 'ON', 'x0': words[0]['x0'], 'x1': mid - 1}, {'text': 'E', 'x0': mid + 1, 'x1': words[0]['x1']}] + words[1:]
        model = sg.build_model(self.states, ocr, brighten=False)
        cue = model['cues'][0]
        self.assertEqual(cue['status'], 'ok')
        self.assertEqual(cue['words'][0]['text'], 'ON E')
        self.assertTrue(cue['text_split_by_position'])

    # A reading that matches the pixel words one to one is not marked as split by position.
    def test_a_one_to_one_reading_is_not_marked(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        self.assertFalse(any(c['text_split_by_position'] for c in model['cues']))
        self.assertEqual(model['split_by_position'], [])

    # An ordinary track whose three colours ARE found (whole lines in turn) gets through to the second pass (it has cues) and is still not a
    # sing-along track: no word ever steps from one colour to the next.
    def test_ordinary_three_colour_track_reaches_the_second_pass_and_is_not_sing_along(self):
        path = Path(self.folder.name) / 'three.sup'
        path.write_bytes(fx.ordinary_three_colour_track())
        states = sg.read_states(self.program, path)
        self.assertFalse(states['degenerate'])
        self.assertGreater(len(states['cues']), 0)
        self.assertFalse(sg.detect(states)[0])

    # A line with no readable text is named as left out of the text tracks (its picture is kept), and the notes say the SRT limits when an
    # SRT file was written.
    def test_left_out_lines_are_named_and_srt_limits_are_in_the_notes(self):
        ocr = fake_ocr(self.cues)
        ocr[1] = None
        model = sg.build_model(self.states, ocr, brighten=False)
        self.assertEqual([c['id'] for c in model['left_out']], [1])
        self.assertIn('left out of the text tracks', ' '.join(model['notes']))
        self.assertIn('SRT limits', sg.notes_text(model, ['ass', 'srt']))
        self.assertNotIn('SRT limits', sg.notes_text(model, ['ass']))

    # The notes list the kinds of file made, in plain words, and never quote a working file name: those names do not exist once saved.
    def test_notes_name_kinds_of_file_not_working_names(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False, source='03.en.sup', language='en')
        text = sg.notes_text(model, ['ass', 'vtt', 'ttml', 'json', 'tx3g'])
        self.assertNotIn('03.en', text)
        # An MP4 and an MKV of one film get the same notes, so saving both never finds a "different" file (D-619).
        self.assertEqual(text, sg.notes_text(model, ['ass', 'vtt', 'ttml', 'json']))
        for word in ('ASS', 'WebVTT', 'TTML', 'JSON', 'beside this file, or inside the MKV'):
            self.assertIn(word, text)
        self.assertNotIn('model file', ' '.join(model['notes']))

    # A line Vision is unsure of, and a line that could not be read at all, are listed too.
    def test_low_confidence_and_unread_lines_are_listed(self):
        model = sg.build_model(self.states, fake_ocr(self.cues, confidence=0.3), brighten=False)
        self.assertEqual(len(model['review']), 3)
        ocr = fake_ocr(self.cues)
        ocr[1] = None
        model = sg.build_model(self.states, ocr, brighten=False)
        self.assertEqual([r['id'] for r in model['review']], [1])

    # ASS: one event per line with a timed colour change for every swap, \k never used, positions and colours in BGR.
    def test_ass(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        text = sg.write_ass(model)
        self.assertNotIn('\\k', text)
        events = [l for l in text.splitlines() if l.startswith('Dialogue:')]
        self.assertEqual(len(events), 3)
        swaps = sum(len(w['swaps']) - 1 for c in model['cues'] for w in c['words'])
        self.assertEqual(sum(e.count('\\t(') for e in events), swaps)
        # The unsung colour #8B8A83 is written blue first.
        self.assertIn('&H838A8B&', events[0])
        self.assertIn('PlayResX: 1920', text)

    # WebVTT: colour classes with the exact colours, one cue per state interval.
    def test_vtt(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        text = sg.write_vtt(model)
        self.assertIn('::cue(.c8C8758) { color: #8C8758; }', text)
        self.assertIn('<c.c8B8A83>', text)
        self.assertGreater(text.count('-->'), 3)

    # TTML: every swap is a timed colour set on its word.
    def test_ttml(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        text = sg.write_ttml(model)
        swaps = sum(len(w['swaps']) - 1 for c in model['cues'] for w in c['words'])
        self.assertEqual(text.count('<set '), swaps)
        self.assertEqual(text.count('<p '), 3)

    # SRT: one cue per state interval, a <font> colour on each word, in time order.
    def test_srt(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        text = sg.write_srt(model)
        self.assertIn('<font color="#8C8758">', text)
        starts = [m for m in re.findall(r'(\d\d:\d\d:\d\d,\d\d\d) -->', text)]
        self.assertEqual(starts, sorted(starts))
    # tx3g samples: colour run on every word, the colours change between consecutive samples, ranges are inside the text.
    def test_tx3g_samples(self):
        model = sg.build_model(self.states, fake_ocr(self.cues), brighten=False)
        samples = sg.tx3g_samples(model)
        self.assertGreater(len(samples), 10)
        for sample in samples:
            self.assertLess(sample['start'], sample['end'])
            for first, last, _face, _size, (r, g, b, _a) in sample['runs']:
                self.assertLessEqual(last, len(sample['text']))
                if sample['text'][first:last].strip():
                    self.assertIn((r, g, b), (fx.UNSUNG, fx.CURRENT, fx.SUNG))
        first_line = [s for s in samples if s['text'].startswith('ONE TWO THREE FOUR')]
        self.assertTrue(any(a['runs'] != b['runs'] for a, b in zip(first_line, first_line[1:])))

    # The pictures for text reading are written, one per cue, at the size of the subtitle picture.
    def test_pictures_for_reading(self):
        folder = Path(self.folder.name) / 'pics'
        folder.mkdir()
        pictures = sg.render_pictures(self.program, self.sup, self.cues, folder)
        self.assertEqual(len(pictures), 3)
        for picture in pictures:
            self.assertTrue((folder / picture['file']).exists())
            self.assertGreater(picture['width'], 200)
        header = (folder / pictures[0]['file']).read_bytes()[:2]
        self.assertEqual(header, b'BM')

    # The line of a text-reading result that belongs to a cue is the one at the cue's rows; fractions become pixel columns.
    def test_line_for_cue(self):
        cue = {'band': [100, 140]}
        picture = {'width': 1000, 'height': 400}
        result = {'lines': [{'text': 'TOP', 'y': 0.0, 'h': 0.1, 'confidence': 1, 'words': []},
                            {'text': 'AB CD', 'y': 0.24, 'h': 0.12, 'confidence': 0.9,
                             'words': [{'text': 'AB', 'x0': 0.1, 'x1': 0.2}, {'text': 'CD', 'x0': 0.3, 'x1': 0.4}]}]}
        line = sg.line_for_cue(cue, picture, result)
        self.assertEqual(line['text'], 'AB CD')
        self.assertEqual([(w['x0'], w['x1']) for w in line['words']], [(100, 200), (300, 400)])
        self.assertIsNone(sg.line_for_cue(cue, picture, None))


if __name__ == '__main__':
    unittest.main()


# Render the ASS text with libass (a small C program, tests/ass_render_check.c) and look at the colours of the letters at three
# moments (D-447). Skipped with a reason when libass (and pkg-config) is not installed.
def libass_flags():
    """Return the compiler flags for libass, or None when it is not installed."""
    import subprocess
    pkg = shutil.which('pkg-config')
    if not pkg or subprocess.run([pkg, '--exists', 'libass']).returncode:
        return None
    return subprocess.run([pkg, '--cflags', '--libs', 'libass'], capture_output=True, text=True).stdout.split()


@unittest.skipUnless(libass_flags() and Path(CLANG).exists(), 'libass (with pkg-config) is not installed, so the ASS text is not rendered')
class AssRenderTests(unittest.TestCase):
    # Colours found in a frame: how many pixels are within 3 of each given colour.
    @staticmethod
    def counts(frame, colours):
        found = {name: 0 for name in colours}
        for i in range(0, len(frame), 3):
            pixel = tuple(frame[i:i + 3])
            for name, rgb in colours.items():
                if all(abs(a - b) <= 3 for a, b in zip(pixel, rgb)):
                    found[name] += 1
        return found

    # At the start every word is unsung grey; part way the sweep has sung and unsung words; at the end all are sung.
    def test_colours_change_at_the_swap_times(self):
        import subprocess
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            program = sg.compile_reader(ROOT / 'src' / 'engine' / 'pgs_states.c', folder / 'pgs_states')
            data, _ = fx.sing_along_track([{'start': 0.2, 'widths': [120, 200, 90], 'step': 0.5, 'tail': 0.6}], offset=0.0)
            sup = folder / 'one.sup'
            sup.write_bytes(data)
            states = sg.read_states(program, sup)
            model = sg.build_model(states, fake_ocr(sg.clean_cues(states)), brighten=False)
            (folder / 'sing.ass').write_text(sg.write_ass(model), encoding='utf-8')
            renderer = folder / 'ass_render_check'
            subprocess.run([CLANG, '-O2', str(ROOT / 'tests' / 'ass_render_check.c'), '-o', str(renderer), *libass_flags()], check=True, capture_output=True)
            subprocess.run([str(renderer), str(folder / 'sing.ass'), str(folder / 'f'), '300', '1200', '2200'], check=True, capture_output=True)
            colours = {'unsung': fx.UNSUNG, 'current': fx.CURRENT, 'sung': fx.SUNG}
            seen = {ms: self.counts((folder / f'f_{ms}.ppm').read_bytes()[17:], colours) for ms in (300, 1200, 2200)}
            self.assertGreater(seen[300]['unsung'], 300, seen)
            self.assertEqual(seen[300]['sung'], 0, seen)
            self.assertGreater(seen[1200]['sung'], 100, seen)
            self.assertGreater(seen[1200]['unsung'], 100, seen)
            self.assertGreater(seen[2200]['sung'], 300, seen)
            self.assertEqual(seen[2200]['unsung'], 0, seen)
