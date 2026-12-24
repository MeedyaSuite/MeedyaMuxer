# Check the C program that measures HDR picture brightness (src/engine/hdr_measure.c) on small hand-made pictures.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

The program reads raw 10-bit pictures and reports, scene by scene, how many pixels have each brightness and the extremes. These
cases feed it pictures whose every pixel is known (made here, no FFmpeg needed), so the answer can be worked out by hand: the
counts per brightness are exact, scene cuts are found where the picture jumps (and read from a list when one is given), the
limited and full colour ranges both map their top code to the top of the scale, and a broken input or command line stops the
program with the right status. The program is compiled with Apple's clang (the tests are skipped without it)."""
import array
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import hdr_measure as measure

SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'hdr_measure.c'
CLANG = os.path.exists('/usr/bin/xcrun')


# A P010 picture (brightness plane, then interleaved colour plane; the 10-bit codes sit in the top bits of 16) of size w x h with
# `rows` giving (pixel count, 10-bit brightness code) in raster order. Colour is neutral (512).
def picture(w, h, rows, chroma=512):
    luma = array.array('H')
    for count, code in rows:
        luma.extend([code << 6] * count)
    assert len(luma) == w * h
    colour = array.array('H', [chroma << 6] * (w * h // 2))
    return luma.tobytes() + colour.tobytes()


# Run the program on `data` and parse its records. Returns (exit status, scenes, progress list, end value).
def run(program, w, h, data, rng='limited', cuts=None, folder=None):
    command = [str(program), str(w), str(h), rng]
    if cuts is not None:
        path = Path(folder) / 'cuts.txt'
        path.write_text('\n'.join(map(str, cuts)))
        command.append(str(path))
    done = subprocess.run(command, input=data, capture_output=True)
    out, o, scenes, progress, end = done.stdout, 0, [], [], None
    while o < len(out):
        tag, value = struct.unpack_from('<II', out, o)
        o += 8
        if tag == 2:
            first, pictures = struct.unpack_from('<QQ', out, o)
            o += 16
            histogram = struct.unpack_from('<4096Q', out, o)
            o += 4096 * 8
            codes = struct.unpack_from('<5I', out, o)
            o += 20
            half = struct.unpack_from('<QQ', out, o)
            o += 16
            scenes.append({'first': first, 'pictures': pictures, 'histogram': histogram, 'codes': codes, 'half': half})
        elif tag == 1:
            progress.append(value)
        else:
            end = value
    return done.returncode, scenes, progress, end


# The 12-bit code a 10-bit limited-range brightness code becomes (grey: R'=G'=B').
def code12(y10, limited=True):
    return round((y10 - 64) * 4095 / 876) if limited else round(y10 * 4095 / 1023)


@unittest.skipUnless(CLANG, 'Apple clang is needed')
class Helper(unittest.TestCase):
    W, H = 320, 180
    N = W * H

    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.program = measure.compile_helper(SOURCE, cls.scratch / 'hdr_measure')
        n = cls.N
        # Three scenes of 3 pictures each, with very different brightness (so detection finds the cuts, with a 12-picture
        # minimum applied only later by the Python side).
        cls.a = picture(cls.W, cls.H, [(n * 88 // 100, 400), (n * 10 // 100, 600), (n - n * 88 // 100 - n * 10 // 100, 800)])
        cls.b = picture(cls.W, cls.H, [(n - n // 100, 100), (n // 100, 300)])
        cls.c = picture(cls.W, cls.H, [(n, 900)])
        cls.data = cls.a * 3 + cls.b * 3 + cls.c * 3

    def test_counts_extremes_and_cuts_from_a_list(self):
        status, scenes, _, end = run(self.program, self.W, self.H, self.data, cuts=[3, 6], folder=self.scratch)
        self.assertEqual((status, end, [(s['first'], s['pictures']) for s in scenes]), (0, 9, [(0, 3), (3, 3), (6, 3)]))
        n = self.N
        hist = scenes[0]['histogram']
        # Scene A: 88 % at 400, 10 % at 600, the rest at 800, each three times; allow the colour maths one code of rounding.
        for count, y10 in ((n * 88 // 100, 400), (n * 10 // 100, 600), (n - n * 88 // 100 - n * 10 // 100, 800)):
            wanted = code12(y10)
            self.assertEqual(sum(hist[wanted - 1:wanted + 2]), 3 * count, y10)
        self.assertEqual(sum(hist), 3 * n)
        # The highest value of each channel is the brightest pixel, and the codes agree with the histogram.
        top = max(i for i, c in enumerate(hist) if c)
        self.assertEqual(scenes[0]['codes'][:3], (top, top, top))
        self.assertEqual(scenes[0]['codes'][4], top)
        self.assertEqual(sum(scenes[2]['histogram'][code12(900) - 1:code12(900) + 2]), 3 * n)

    def test_cuts_are_detected_when_no_list_is_given(self):
        status, scenes, _, end = run(self.program, self.W, self.H, self.data)
        self.assertEqual((status, end), (0, 9))
        self.assertEqual([(s['first'], s['pictures']) for s in scenes], [(0, 3), (3, 3), (6, 3)])

    def test_no_cut_inside_a_steady_picture(self):
        status, scenes, _, _ = run(self.program, self.W, self.H, self.a * 20)
        self.assertEqual((status, [(s['first'], s['pictures']) for s in scenes]), (0, [(0, 20)]))

    def test_progress_is_reported(self):
        _, _, progress, end = run(self.program, self.W, self.H, self.a * 70)
        self.assertEqual((progress, end), ([32, 64], 70))

    def test_the_top_code_is_the_top_of_the_scale_in_both_ranges(self):
        for rng, top in (('limited', 940), ('full', 1023)):
            with self.subTest(rng=rng):
                _, scenes, _, _ = run(self.program, 16, 16, picture(16, 16, [(256, top)]), rng)
                self.assertEqual(scenes[0]['codes'][:3], (4095, 4095, 4095))
                self.assertEqual(scenes[0]['histogram'][4095], 256)
        # Black is code 0 in both ranges.
        _, scenes, _, _ = run(self.program, 16, 16, picture(16, 16, [(256, 64)]), 'limited')
        self.assertEqual(scenes[0]['histogram'][0], 256)
        _, scenes, _, _ = run(self.program, 16, 16, picture(16, 16, [(256, 0)]), 'full')
        self.assertEqual(scenes[0]['histogram'][0], 256)

    def test_level_one_numbers_come_from_the_half_size_picture(self):
        # A flat picture: minimum, maximum and average are the same code.
        _, scenes, _, _ = run(self.program, 16, 16, picture(16, 16, [(256, 500)]))
        scene = scenes[0]
        wanted = code12(500)
        self.assertEqual((scene['codes'][3], scene['codes'][4]), (wanted, wanted))
        self.assertEqual(scene['half'], (wanted * 64, 64))

    def test_a_small_picture_works(self):
        status, scenes, _, end = run(self.program, 2, 2, picture(2, 2, [(4, 500)]))
        self.assertEqual((status, end, scenes[0]['pictures']), (0, 1, 1))

    def test_bad_input_and_bad_commands(self):
        # An input that stops in the middle of a picture.
        self.assertEqual(run(self.program, self.W, self.H, self.a[:-10])[0], 2)
        # Odd size, unknown range, a missing cuts file and too few arguments.
        self.assertEqual(run(self.program, 15, 16, b'')[0], 1)
        self.assertEqual(run(self.program, 16, 16, b'', 'wide')[0], 1)
        self.assertEqual(subprocess.run([str(self.program), '16', '16', 'limited', str(self.scratch / 'none.txt')], capture_output=True).returncode, 1)
        self.assertEqual(subprocess.run([str(self.program)], capture_output=True).returncode, 1)

    # Scenario (build 99 note 5): a measuring thread that cannot start, or a band that cannot get memory, stops the program with status 3
    # instead of reporting numbers from an unmeasured band. The failures are forced with compile switches.
    def test_thread_and_memory_failures_stop_the_program(self):
        for switch in ('HDR_MEASURE_TEST_NO_THREAD', 'HDR_MEASURE_TEST_NO_MEMORY'):
            with self.subTest(switch=switch):
                program = self.scratch / f'forced-{switch}'
                subprocess.run(['/usr/bin/xcrun', 'clang', '-O2', f'-D{switch}=1', str(SOURCE), '-o', str(program), '-lm'], check=True, capture_output=True)
                self.assertEqual(run(program, self.W, self.H, self.a)[0], 3)


if __name__ == '__main__':
    unittest.main()
