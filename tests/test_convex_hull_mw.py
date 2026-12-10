# Our own convex hull routine for the bundled IAMF decoder (D-312): checked against known point sets.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""third_party/libiamf/convex_hull_mw.c replaces a copied file in the IAMF reference decoder at build time. These tests
compile it with a small C driver and stand-in headers (no decoder sources are needed) and check it on hand-made point sets
and on random sets compared with a slow, independent method. The driver reads the points from standard input."""
# os joins paths.
import os
# random makes repeatable random point sets.
import random
# Path handles file locations portably.
from pathlib import Path
# shutil finds the C compiler.
import shutil
# subprocess compiles and runs the driver.
import subprocess
# tempfile makes the throwaway build folder.
import tempfile
# unittest is the standard test framework.
import unittest

# Project root (this file is in tests/).
ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "third_party" / "libiamf" / "convex_hull_mw.c"

# Stand-ins for the decoder's two headers (the real ones declare the same names).
STUB_CONFIG = "typedef double auto_float_t;\n"
STUB_HULL = (
    '#include "oar_config.h"\n'
    "struct Point { auto_float_t x, y; };\n"
    "int convexHull(struct Point in[], int n, struct Point out[], int *k);\n"
)
# Driver: first line n, then n lines "x y"; prints k, then the hull corners; also prints the return value.
DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include "convex_hull.h"
int main(void) {
  int n, k = -99, i, r;
  if (scanf("%d", &n) != 1) return 2;
  struct Point *in = malloc(sizeof(struct Point) * (n > 0 ? n : 1));
  struct Point *out = malloc(sizeof(struct Point) * (n > 0 ? n : 1));
  for (i = 0; i < n; ++i) { double x, y; if (scanf("%lf %lf", &x, &y) != 2) return 2; in[i].x = x; in[i].y = y; }
  r = convexHull(in, n, out, &k);
  printf("%d %d\n", r, k);
  for (i = 0; i < k; ++i) printf("%.17g %.17g\n", (double)out[i].x, (double)out[i].y);
  return 0;
}
"""


def cross(a, b, c):
    """Positive when a, b, c turn counter-clockwise."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def slow_corners(points):
    """Corners of the hull by a slow method: a point is a corner when it is not inside, or on an edge of, any triangle or
    segment made by other points. Shares no logic with the C code."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return set(pts)
    corners = set()
    for p in pts:
        others = [q for q in pts if q != p]
        inside = False
        for i, a in enumerate(others):
            for j in range(i + 1, len(others)):
                b = others[j]
                # On the segment a-b (collinear and between).
                if cross(a, b, p) == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]):
                    inside = True
                    break
                for m in range(j + 1, len(others)):
                    c = others[m]
                    d1, d2, d3 = cross(a, b, p), cross(b, c, p), cross(c, a, p)
                    if (d1 >= 0 and d2 >= 0 and d3 >= 0) or (d1 <= 0 and d2 <= 0 and d3 <= 0):
                        if cross(a, b, c) != 0:
                            inside = True
                            break
                if inside:
                    break
            if inside:
                break
        if not inside:
            corners.add(p)
    return corners


@unittest.skipUnless(shutil.which("cc"), "no C compiler")
class ConvexHullTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        build = Path(cls.tmp.name)
        (build / "oar_config.h").write_text(STUB_CONFIG)
        (build / "convex_hull.h").write_text(STUB_HULL)
        (build / "driver.c").write_text(DRIVER)
        cls.exe = build / "driver"
        subprocess.run(
            ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", str(build), str(SOURCE), str(build / "driver.c"), "-o", str(cls.exe)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def hull(self, points):
        """Run the driver; return (return value, list of corner tuples)."""
        text = "%d\n" % len(points) + "".join("%r %r\n" % (x, y) for x, y in points)
        out = subprocess.run([str(self.exe)], input=text, capture_output=True, text=True, check=True).stdout.splitlines()
        ret, k = (int(v) for v in out[0].split())
        corners = [tuple(float(v) for v in line.split()) for line in out[1:]]
        self.assertEqual(len(corners), k)
        self.assertEqual(ret, k)
        return corners

    def test_square_with_inside_point_is_counter_clockwise_from_smallest_x(self):
        # Corners of a square plus a point inside: four corners, counter-clockwise, starting at the smallest x (then smallest y).
        got = self.hull([(1, 1), (0, 0), (1, 0), (0, 1), (0.5, 0.5)])
        self.assertEqual(got, [(0, 0), (1, 0), (1, 1), (0, 1)])

    def test_triangle(self):
        self.assertEqual(self.hull([(0, 0), (4, 0), (2, 3)]), [(0, 0), (4, 0), (2, 3)])

    def test_clockwise_input_still_gives_counter_clockwise_output(self):
        self.assertEqual(self.hull([(0, 0), (0, 2), (2, 2), (2, 0)]), [(0, 0), (2, 0), (2, 2), (0, 2)])

    def test_points_on_an_edge_are_left_out(self):
        got = self.hull([(0, 0), (1, 0), (2, 0), (2, 2), (0, 2)])
        self.assertEqual(got, [(0, 0), (2, 0), (2, 2), (0, 2)])

    def test_repeated_points_appear_once(self):
        self.assertEqual(self.hull([(0, 0), (0, 0), (3, 0), (3, 0), (0, 3)]), [(0, 0), (3, 0), (0, 3)])

    def test_all_points_in_a_line_gives_the_two_ends(self):
        self.assertEqual(self.hull([(2, 2), (0, 0), (1, 1), (3, 3)]), [(0, 0), (3, 3)])

    def test_one_and_two_points(self):
        self.assertEqual(self.hull([(5, 5)]), [(5, 5)])
        self.assertEqual(self.hull([(5, 5), (1, 2)]), [(1, 2), (5, 5)])

    def test_every_point_a_corner_fits_in_n_outputs(self):
        # Points on a circle: every one is a corner, so the output buffer (size n) is exactly full.
        import math
        pts = [(math.cos(2 * math.pi * i / 24), math.sin(2 * math.pi * i / 24)) for i in range(24)]
        got = self.hull(pts)
        self.assertEqual(len(got), 24)
        self.assertEqual(got[0], min(pts))

    def test_speaker_like_ring_in_the_horizontal_plane(self):
        # A 7.1-like ring of speaker positions (x forward, y left) plus a point at the centre, in an odd input order.
        ring = [(1.0, 0.0), (0.866, 0.5), (0.866, -0.5), (0.0, 1.0), (0.0, -1.0), (-0.707, 0.707), (-0.707, -0.707), (0.0, 0.0)]
        got = self.hull(ring)
        self.assertEqual(set(got), set(ring) - {(0.0, 0.0)})
        self.assertEqual(got[0], (-0.707, -0.707))
        for i in range(len(got)):
            self.assertGreater(cross(got[i], got[(i + 1) % len(got)], got[(i + 2) % len(got)]), 0)

    def test_random_sets_match_a_slow_method_and_are_convex_counter_clockwise(self):
        rng = random.Random(20261210)
        for _ in range(60):
            n = rng.randint(1, 24)
            # Small whole-number grid, so repeats and collinear points are common.
            pts = [(float(rng.randint(-4, 4)), float(rng.randint(-4, 4))) for _ in range(n)]
            got = self.hull(pts)
            self.assertEqual(set(got), slow_corners(pts), pts)
            self.assertEqual(len(got), len(set(got)))
            if len(got) >= 3:
                for i in range(len(got)):
                    self.assertGreater(cross(got[i], got[(i + 1) % len(got)], got[(i + 2) % len(got)]), 0, pts)
                self.assertEqual(got[0], min(got))

    def test_invalid_input_reports_failure(self):
        self.assertTrue(SOURCE.is_file())
        text = "0\n"
        out = subprocess.run([str(self.exe)], input=text, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out[:2], ["-1", "0"])


if __name__ == "__main__":
    unittest.main()
