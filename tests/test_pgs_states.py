# The sing-along pixel reader pgs_states.c, on synthetic sing-along and ordinary tracks (D-447, #598 stage 1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

The C program that reads an animated PGS subtitle track is compiled and run on tracks made here (no real disc data). It must
find the three colours of the sweep without being told them, give each word its exact swap times, split a line when the lyric
line is replaced, and report a plain track (one colour, or a speaker colour per line) as having no sweep. Needs clang."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import singalong_fixtures as fx

CLANG = shutil.which('clang') or '/usr/bin/clang'


# Compile pgs_states.c once for the whole test run. Output: the program's path (in a temporary folder removed at exit).
def build_program(folder):
    """Compile src/engine/pgs_states.c with clang and return the path of the program."""
    program = Path(folder) / 'pgs_states'
    subprocess.run([CLANG, '-O2', '-Wall', '-Werror', str(ROOT / 'src' / 'engine' / 'pgs_states.c'), '-o', str(program), '-lm'], check=True)
    return program


@unittest.skipUnless(Path(CLANG).exists(), 'clang is needed to compile pgs_states.c')
class PgsStatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One temporary folder for the compiled program and the generated tracks.
        cls.folder = tempfile.TemporaryDirectory()
        cls.program = build_program(cls.folder.name)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    # Run the program on bytes of a .sup and return its JSON.
    def read(self, data, name='t.sup'):
        path = Path(self.folder.name) / name
        path.write_bytes(data)
        return json.loads(subprocess.run([str(self.program), str(path)], check=True, capture_output=True, text=True).stdout)

    LINES = [{'start': 1.0, 'widths': [120, 200, 90, 160], 'step': 0.5},
             {'start': 6.0, 'widths': [150, 110, 180], 'step': 0.6}]

    # The three colours are found from the track itself and are the exact fixture colours.
    def test_finds_the_three_colours_without_being_told(self):
        data, _ = fx.sing_along_track(self.LINES)
        result = self.read(data)
        self.assertFalse(result['degenerate'])
        self.assertEqual([g['state'] for g in result['groups']], ['unsung', 'current', 'sung'])
        self.assertEqual([tuple(g['rgb']) for g in result['groups']], [fx.UNSUNG, fx.CURRENT, fx.SUNG])

    # Every word's swap times match the times the fixture was built with, to within one redraw (1/12 second).
    def test_word_swap_times_match_the_fixture(self):
        data, expected = fx.sing_along_track(self.LINES)
        result = self.read(data)
        self.assertEqual(len(result['cues']), 2)
        for cue, want in zip(result['cues'], expected):
            self.assertEqual(len(cue['words']), len(want['words']))
            for word, times in zip(cue['words'], want['words']):
                seen = {state: t for t, state in word['hist']}
                self.assertAlmostEqual(seen[1] - 100.0, times['current'], delta=1 / 12 + 1e-3)
                self.assertAlmostEqual(seen[2] - 100.0, times['sung'], delta=1 / 12 + 1e-3)

    # Word boxes are where the fixture drew them.
    def test_word_boxes(self):
        data, _ = fx.sing_along_track(self.LINES)
        cue = self.read(data)['cues'][0]
        widths = [b['box'][1] - b['box'][0] for b in cue['words']]
        self.assertEqual(widths, [120, 200, 90, 160])
        self.assertEqual(cue['x'], 400)

    # The line is on screen for as long as the fixture drew it, and the fade-in is not counted as fully opaque.
    def test_line_times_and_fade(self):
        data, expected = fx.sing_along_track(self.LINES)
        cue = self.read(data)['cues'][0]
        self.assertAlmostEqual(cue['start'] - 100.0, expected[0]['start'], delta=0.01)
        self.assertAlmostEqual(cue['end'] - 100.0, expected[0]['end'], delta=0.01)
        self.assertGreater(cue['opaque'][0], cue['start'])

    # A new lyric line drawn over the old one without a clear screen starts a new cue (a sung word turns back to unsung).
    def test_line_replaced_in_place_splits_the_cue(self):
        data = bytearray()
        number = 0
        for t in range(0, 36):
            # Second half of the run shows another line of the same size, starting unsung again.
            later = t >= 18
            states = [(120, 3), (200, 3), (90, 3)] if not later else [(120, 1), (200, 1), (90, 1)]
            if t == 14:
                states = [(120, 3), (200, 3), (90, 2)]
            if t == 22:
                states = [(120, 2), (200, 1), (90, 1)]
            number += 1
            data += fx.picture_set(round((100 + t / 12) * 90000), fx.line_rows(states), x=400, number=number, state=0x80 if t == 0 else 0)
        # Also a first stretch where every colour appears, so the colour finder has all three.
        data += fx.picture_set(round((100 + 3.2) * 90000), fx.line_rows([(120, 1), (200, 2), (90, 3)]), x=400, number=99)
        data += fx.empty_set(round((100 + 4) * 90000), 100)
        result = self.read(bytes(data))
        self.assertGreaterEqual(len(result['cues']), 2)
        self.assertTrue(result['cues'][0]['split'])

    # A short line followed in the same place by a much wider line is two lyric lines, not one line whose word boxes split.
    def test_wider_line_in_the_same_place_is_a_new_cue(self):
        data = bytearray()
        number = 0
        for t in range(0, 24):
            states = [(120, 1), (200, 2)] if t < 8 else [(120, 1), (200, 1), (90, 1), (160, 2), (140, 3), (100, 1)]
            number += 1
            data += fx.picture_set(round((100 + t / 12) * 90000), fx.line_rows(states), x=400, number=number, state=0x80 if t == 0 else 0)
        data += fx.picture_set(round((100 + 2.1) * 90000), fx.line_rows([(120, 3), (200, 3)]), x=400, number=99)
        data += fx.empty_set(round((100 + 3) * 90000), 100)
        result = self.read(bytes(data))
        counts = [len(c['words']) for c in result['cues'] if c['end'] - c['start'] > 0.3]
        self.assertIn(2, counts)
        self.assertIn(6, counts)

    # One line whose word being sung turns bold and wider moves the line's edges by about 20 pixels. That is still ONE line (on the real
    # track this cut about a hundred lines in two, D-450). The being-sung word is 22 pixels wider than when it is not sung.
    def test_bold_word_moving_the_edges_does_not_split_the_line(self):
        widths = [120, 200, 90, 160]
        data = bytearray()
        number = 0
        for t in range(0, 40):
            current = t // 10  # which word is being sung (0 to 3), one word every ten frames
            states = []
            for k, w in enumerate(widths):
                if k < current:
                    states.append((w, 3))
                elif k == current:
                    states.append((w + 22, 2))
                else:
                    states.append((w, 1))
            number += 1
            data += fx.picture_set(round((100 + t / 12) * 90000), fx.line_rows(states), x=400, number=number, state=0x80 if t == 0 else 0)
        data += fx.picture_set(round((100 + 3.5) * 90000), fx.line_rows([(120, 3), (200, 3), (90, 3), (160, 3)]), x=400, number=99)
        data += fx.empty_set(round((100 + 4) * 90000), 100)
        result = self.read(bytes(data))
        long_cues = [c for c in result['cues'] if c['end'] - c['start'] > 0.3]
        self.assertEqual(len(long_cues), 1, [(c['start'], c['end']) for c in result['cues']])
        self.assertEqual(len(long_cues[0]['words']), 4)

    # A different line of the same number of words, in the same place, that starts afresh after the old line had made progress is a
    # new cue even though no word turned back to unsung (the new first word is already being sung and the old words were not the same).
    def test_fresh_line_with_the_same_word_count_but_far_edges_is_a_new_cue(self):
        data = bytearray()
        number = 0
        for t in range(0, 24):
            states = [(120, 3), (200, 2), (90, 1)] if t < 12 else [(320, 2), (150, 1), (170, 1)]
            number += 1
            data += fx.picture_set(round((100 + t / 12) * 90000), fx.line_rows(states), x=400, number=number, state=0x80 if t == 0 else 0)
        data += fx.picture_set(round((100 + 2.1) * 90000), fx.line_rows([(120, 1), (200, 3), (90, 3)]), x=400, number=99)
        data += fx.empty_set(round((100 + 3) * 90000), 100)
        result = self.read(bytes(data))
        starts = [round(c['start'], 2) for c in result['cues']]
        self.assertIn(101.0, starts, starts)  # the new line starts when its picture changes (the last cue is the colour-finder picture)

    # A damaged file of endless long runs must not overflow the column counter or write outside the picture (D-452): the reader ends
    # normally. Also built with the address and undefined-behaviour checkers when the compiler has them.
    def test_damaged_endless_runs_do_not_overflow(self):
        data = fx.damaged_runs_track()
        result = self.read(data, 'damaged.sup')
        self.assertIn('cues', result)
        checked = Path(self.folder.name) / 'pgs_checked'
        built = subprocess.run([CLANG, '-O1', '-g', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
                                str(ROOT / 'src' / 'engine' / 'pgs_states.c'), '-o', str(checked), '-lm'], capture_output=True)
        if built.returncode == 0:
            path = Path(self.folder.name) / 'damaged.sup'
            path.write_bytes(data)
            run = subprocess.run([str(checked), str(path)], capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr[:800])
            self.assertNotIn('runtime error', run.stderr)

    # A track with far too many different colours must end quickly and be reported as having no colour groups (D-452); before the
    # table was capped the reader looped for ever.
    def test_too_many_colours_ends_and_is_degenerate(self):
        path = Path(self.folder.name) / 'many.sup'
        path.write_bytes(fx.many_colours_track())
        run = subprocess.run([str(self.program), str(path)], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0)
        self.assertTrue(json.loads(run.stdout)['degenerate'])

    # A plain track (one colour) is reported degenerate: no sweep to find, and the second pass is skipped.
    def test_plain_track_has_no_colour_groups(self):
        result = self.read(fx.ordinary_track())
        self.assertTrue(result['degenerate'])
        self.assertEqual(result['cues'], [])

    # A track with a speaker colour per line has two colours and no word ever changes: no word goes through the three states.
    def test_speaker_colour_track_has_no_progression(self):
        result = self.read(fx.ordinary_track(speakers=True))
        progressed = [w for c in result['cues'] for w in c['words'] if [s for _, s in w['hist']][:3] == [0, 1, 2]]
        self.assertEqual(progressed, [])

    # An empty file or a file that is not PGS gives an empty, plain result and a successful exit.
    def test_empty_file(self):
        result = self.read(b'')
        self.assertEqual(result['cues'], [])
        self.assertTrue(result['degenerate'])


if __name__ == '__main__':
    unittest.main()
